# tests/test_dockerproxy.py - the Docker socket proxy of Luntu's runner (RUI-10, Issue 32).
"""The runner's policy as a table, the request-head parser, the byte forwarding with half-close, and the Compose model
that gives the host's Docker socket to the proxy and not to the runner. No Docker needed."""

import asyncio
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

try:  # The installed test suite of the Debian package has no PyYAML: the Compose model checks are skipped there.
    import yaml
except ImportError:
    yaml = None

from loaf import dockerproxy
from loaf.dockerproxy import Policy, Refused, Route, decide
from tests import DATA


def compose(path):
    """The Compose file, with Compose's own tags (!reset, !override) as plain values."""
    class ComposeLoader(yaml.SafeLoader):
        pass

    ComposeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)
    return yaml.load(path.read_text(encoding="utf-8"), Loader=ComposeLoader) or {}

sys.path.insert(0, str(DATA / "docker" / "luntu"))
from luntu import template  # noqa: E402

NS = "loaf-px"
WORKER = "loaf/swift:px"
PREPARE = "loaf/dataprep:px"
# The dataset sources: a real folder, a link out of them and a link to a folder in them.
SOURCES = tempfile.mkdtemp(prefix="dockerproxy-sources-")
IMAGE_ID = "sha256:" + "a" * 64
OTHER_ID = "sha256:" + "b" * 64
CONTAINER = "c" * 64
FOREIGN = "d" * 64
ENV = {"LOAF_NAMESPACE": NS, "LOAF_LUNTU_WORKER_IMAGE": WORKER, "LOAF_LUNTU_PREPARE_IMAGE": PREPARE,
       "LOAF_LUNTU_MODELS_VOLUME": f"{NS}-models-research", "LOAF_LUNTU_TRAINING_VOLUME": f"{NS}-models-training",
       "LOAF_LUNTU_DATASETS_VOLUME": f"{NS}-research-datasets", "LOAF_RESEARCH_ONLINE_NETWORK": f"{NS}_research-online",
       "LOAF_LUNTU_SOURCES_HOST": SOURCES + "/", "LOAF_LUNTU_WORKER_MEMORY": str(8 << 30), "LOAF_LUNTU_WORKER_CPUS": "3",
       "LOAF_LUNTU_WORKERS_DIR": str(DATA / "docker/luntu/luntu/workers")}
LIST = f"/v1.45/containers/json?all=1&filters=%7B%22label%22%3A+%5B%22loaf.luntu.job%22%2C+%22loaf.luntu.namespace%3D{NS}%22%5D%7D"
# What Docker answers to the proxy's own checks.
DOCKER = {f"/images/{IMAGE_ID}/json": {"RepoTags": [WORKER]}, f"/images/{OTHER_ID}/json": {"RepoTags": ["alpine:3"]},
          f"/containers/{CONTAINER}/json": {"Config": {"Labels": {"loaf.research.worker": "1", "loaf.luntu.namespace": NS}}},
          f"/containers/{FOREIGN}/json": {"Config": {"Labels": {"com.docker.compose.service": "luntu-guard"}}}}


# A test runner that interleaves modules runs setUpModule and tearDownModule each time it enters and leaves this one.
def setUpModule():
    os.makedirs(os.path.join(SOURCES, "manuals"), exist_ok=True)
    for name, target in (("escape", "/"), ("alias", "manuals")):
        if not os.path.islink(os.path.join(SOURCES, name)):
            os.symlink(target, os.path.join(SOURCES, name))


def tearDownModule():
    shutil.rmtree(SOURCES, ignore_errors=True)


def inspect(path):
    return copy.deepcopy(DOCKER.get(path))


def config():
    return template.Config(namespace=NS, image=WORKER, models_volume=f"{NS}-models-research",
                           training_volume=f"{NS}-models-training", datasets_volume=f"{NS}-research-datasets",
                           memory=8 << 30, cpus=3.0, gpus="all", online=True, online_network=f"{NS}_research-online",
                           prepare_image=PREPARE, sources_host=SOURCES)


def bodies():
    """Every body that luntu/template.py makes, by name."""
    cfg = config()
    train = {"id": "r0123456789ab", "account": "alice", "project": "p0123456789ab", "type": "train-sft",
             "model": "/models/tiny", "datasets": ["/datasets/accounts/d0123456789ab/data.jsonl"],
             "arguments": {"tuner_type": "lora", "num_train_epochs": 1, "max_length": 128}}
    batch = {"nproc": 1, "per_device_batch": 2, "grad_accum": 2, "global_batch": 4, "gpus": [0]}
    export = {"id": "r0123456789ab", "account": "alice", "type": "export", "name": "tiny-pcb:latest",
              "checkpoint": "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4"}
    found = {"train": template.train_body(cfg, train, batch, 1, [], IMAGE_ID),
             "parked": template.parked_body(cfg, train),
             "download": template.download_body(cfg, {"id": "r1", "type": "download", "kind": "model",
                                                      "repository": "o/n"}),
             "prepare": template.prepare_body(cfg, {"id": "r2", "type": "prepare", "source": "manuals",
                                                    "account": "alice", "dataset": "d1"}, gpu=True),
             "generate": template.generate_body(cfg, {"id": "r3", "type": "generate", "account": "alice",
                                                      "source": "/datasets/accounts/d0123456789ab/data.jsonl",
                                                      "dataset": "d2", "engine": "ollama", "model": "t"},
                                                image_id=IMAGE_ID),
             "export-convert": template.export_convert_body(cfg, export, image_id=IMAGE_ID),
             "export-register": template.export_register_body(cfg, export),
             "export-prepare": template.export_prepare_body(cfg, export),
             "promote": template.promote_helper_body(cfg, {"id": "r4", "type": "promote", "name": "x"}, "prepare"),
             "rename": template.container_body(cfg, entrypoint="python3", command=["-I", "-c", template.source("models")],
                                               mounts=[template.volume_mount(cfg.models_volume, "/models")],
                                               labels={"loaf.luntu.job": "probe"}, env={"LOAF_LUNTU_MODELS": "{}"},
                                               device_ids=()),
             "probe": template.container_body(cfg, entrypoint="python3", command=["-I", "-c", "1"], mounts=[],
                                              labels={"loaf.luntu.job": "probe"}, env={}, device_ids=None)}
    return found


def create(body, name=f"{NS}-luntu-r1-train", policy=None):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    return decide(policy or Policy.runner(ENV), "POST", f"/v1.45/containers/create?name={name}", data, inspect)


# RUI-10, Issue 32
class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy.runner(ENV)

    def refused(self, method, target, body=b"", status=403, **options):
        with self.assertRaises(Refused) as caught:
            decide(self.policy, method, target, body, inspect, **options)
        self.assertEqual(caught.exception.status, status, caught.exception.reason)
        return caught.exception.reason

    def test_the_policy_comes_from_the_runners_environment(self):
        self.assertEqual(self.policy.images, {WORKER, PREPARE})
        self.assertEqual(self.policy.networks, {"none", f"{NS}_research-llm", f"{NS}_research-online"})
        self.assertEqual(self.policy.sources, SOURCES)
        self.assertEqual((self.policy.memory, self.policy.cpus), (8 << 30, 3.0))
        offline = Policy.runner({"LOAF_NAMESPACE": NS})
        self.assertEqual((offline.networks, offline.sources, offline.images),
                         ({"none", f"{NS}_research-llm"}, "", {f"loaf/swift:{NS}"}))
        with self.assertRaises(ValueError):
            Policy.runner({**ENV, "LOAF_LUNTU_SOURCES_HOST": "/srv/../etc"})

    def test_every_call_of_the_runner_is_allowed(self):
        quoted = WORKER.replace("/", "%2F").replace(":", "%3A")
        for method, target in (("GET", "/_ping"), ("HEAD", "/_ping"), ("GET", "/v1.45/version"),
                               ("GET", f"/v1.45/images/{quoted}/json"),
                               ("GET", LIST),
                               ("POST", f"/v1.45/containers/{CONTAINER}/start"),
                               ("POST", f"/v1.45/containers/{CONTAINER}/wait"),
                               ("POST", f"/v1.45/containers/{CONTAINER}/stop?t=20"),
                               ("GET", f"/v1.45/containers/{CONTAINER}/json"),
                               ("GET", f"/v1.45/containers/{CONTAINER}/logs?stdout=1&stderr=1&tail=400"),
                               ("DELETE", f"/v1.45/containers/{CONTAINER}?force=1&v=1")):
            with self.subTest(method=method, target=target):
                decide(self.policy, method, target, b"", inspect)

    def test_every_body_of_the_worker_template_is_accepted(self):
        for name, body in bodies().items():
            with self.subTest(body=name):
                create(body)

    def test_other_endpoints_are_refused(self):
        for method, target in (("POST", f"/v1.45/containers/{CONTAINER}/exec"), ("POST", "/exec/abc/start"),
                               ("POST", f"/containers/{CONTAINER}/attach?stream=1"),
                               ("GET", f"/containers/{CONTAINER}/archive?path=/"),
                               ("PUT", f"/containers/{CONTAINER}/archive?path=/"), ("POST", "/commit"),
                               ("GET", f"/containers/{CONTAINER}/export"), ("POST", "/images/create?fromImage=alpine"),
                               ("POST", "/build"), ("POST", "/grpc"), ("POST", "/session"), ("GET", "/info"),
                               ("GET", "/events"), ("POST", "/volumes/create"), ("POST", "/networks/create"),
                               ("POST", f"/containers/{CONTAINER}/kill"), ("POST", f"/containers/{CONTAINER}/update"),
                               ("GET", "/images/alpine%3A3/json"), ("GET", "/images/json"),
                               ("DELETE", "/images/loaf%2Fswift%3Apx"), ("GET", "/_PING"), ("post", "/_ping"),
                               ("POST", "/_ping")):
            with self.subTest(method=method, target=target):
                self.refused(method, target)

    def test_unplain_paths_and_queries_are_refused(self):
        for target in (f"/v1.45//containers/{CONTAINER}/json", f"/v1.45/containers/./{CONTAINER}/json",
                       f"/v1.45/containers/x/../{CONTAINER}/json", "v1.45/_ping", "/_ping#x", "/_ping/",
                       f"/containers/{CONTAINER[:12]}/json", f"/containers/{CONTAINER.upper()}/json",
                       f"/containers/%63{CONTAINER[1:]}/json", "/v1.45/_ping?x=1", "/containers/json?all=1&all=0",
                       "/containers/json?size=1", "/containers/json?a=%%"):
            with self.subTest(target=target):
                self.refused("GET", target)
        self.refused("POST", f"/containers/{CONTAINER}/stop?t=1&signal=KILL")
        self.refused("DELETE", f"/containers/{CONTAINER}?force=1&link=1")

    def test_only_this_deployments_workers_are_touched(self):
        self.assertIn("not a worker", self.refused("DELETE", f"/containers/{FOREIGN}?force=1"))
        self.refused("POST", f"/containers/{FOREIGN}/stop")
        self.assertEqual(self.refused("GET", f"/containers/{'e' * 64}/json", status=404), f"No such container: {'e' * 64}")
        other = Policy.runner({**ENV, "LOAF_NAMESPACE": "loaf-other"})
        with self.assertRaises(Refused):
            decide(other, "POST", f"/containers/{CONTAINER}/start", b"", inspect)

    def test_a_body_is_refused_where_none_belongs_and_upgrades_always(self):
        self.refused("POST", f"/containers/{CONTAINER}/start", b"{}")
        self.refused("GET", "/_ping", upgrade=True)
        with self.assertRaises(Refused):
            decide(self.policy, "POST", f"/containers/create?name={NS}-luntu-x", json.dumps(bodies()["train"]).encode(),
                   inspect, upgrade=True)

    def test_the_name_of_a_worker_has_the_namespace(self):
        for name in ("", "loaf-luntu-x", "x", f"{NS}-luntu-", f"{NS}-luntu-a/b", f"{NS}-guard"):
            with self.subTest(name=name), self.assertRaises(Refused):
                create(bodies()["train"], name=name)
        with self.assertRaises(Refused):
            decide(self.policy, "POST", "/containers/create", json.dumps(bodies()["train"]).encode(), inspect)

    def changed(self, change, name="train"):
        body = copy.deepcopy(bodies()[name])
        change(body, body["HostConfig"])
        with self.assertRaises(Refused) as caught:
            create(body)
        return caught.exception.reason

    def test_bodies_outside_the_template_are_refused(self):
        cases = {
            "privileged": lambda b, h: h.update(Privileged=True),
            "privileged in another case": lambda b, h: h.update(privileged=True),
            "host pid": lambda b, h: h.update(PidMode="host"),
            "host ipc": lambda b, h: h.update(IpcMode="host"),
            "host user namespace": lambda b, h: h.update(UsernsMode="host"),
            "host cgroup namespace": lambda b, h: h.update(CgroupnsMode="host"),
            "host network": lambda b, h: h.update(NetworkMode="host"),
            "bridge network": lambda b, h: h.update(NetworkMode="bridge"),
            "another container's network": lambda b, h: h.update(NetworkMode=f"container:{CONTAINER}"),
            "missing network": lambda b, h: h.pop("NetworkMode"),
            "cap add": lambda b, h: h.update(CapAdd=["SYS_ADMIN"]),
            "cap drop removed": lambda b, h: h.update(CapDrop=[]),
            "devices": lambda b, h: h.update(Devices=[{"PathOnHost": "/dev/sda", "PathInContainer": "/dev/sda",
                                                        "CgroupPermissions": "rwm"}]),
            "binds": lambda b, h: h.update(Binds=["/:/host"]),
            "bind of /": lambda b, h: h["Mounts"].append({"Type": "bind", "Source": "/", "Target": "/host"}),
            "bind of the socket": lambda b, h: h["Mounts"].append(
                {"Type": "bind", "Source": "/var/run/docker.sock", "Target": "/var/run/docker.sock"}),
            "bind outside the sources": lambda b, h: h["Mounts"].append(
                {"Type": "bind", "Source": "/srv/other/x", "Target": "/x", "ReadOnly": True}),
            "bind of the sources folder itself": lambda b, h: h["Mounts"].append(
                {"Type": "bind", "Source": SOURCES, "Target": "/x", "ReadOnly": True}),
            "bind up from the sources": lambda b, h: h["Mounts"].append(
                {"Type": "bind", "Source": f"{SOURCES}/..", "Target": "/x", "ReadOnly": True}),
            "bind two levels down": lambda b, h: h["Mounts"].append(
                {"Type": "bind", "Source": f"{SOURCES}/a/b", "Target": "/x", "ReadOnly": True}),
            "bind of a source writable": lambda b, h: h["Mounts"].append(
                {"Type": "bind", "Source": f"{SOURCES}/a", "Target": "/x"}),
            "bind with propagation": lambda b, h: h["Mounts"].append(
                {"Type": "bind", "Source": f"{SOURCES}/a", "Target": "/x", "ReadOnly": True,
                 "BindOptions": {"Propagation": "rshared"}}),
            "foreign volume": lambda b, h: h["Mounts"].append({"Type": "volume", "Source": "loaf-chats", "Target": "/c"}),
            "luntu's own volume": lambda b, h: h["Mounts"].append(
                {"Type": "volume", "Source": f"{NS}-luntu", "Target": "/s"}),
            "volume with a host path driver": lambda b, h: h["Mounts"].append(
                {"Type": "volume", "Source": f"{NS}-models-research", "Target": "/m2",
                 "VolumeOptions": {"DriverConfig": {"Name": "local", "Options": {"type": "none", "o": "bind",
                                                                                 "device": "/"}}}}),
            "subpath up": lambda b, h: h["Mounts"].append(
                {"Type": "volume", "Source": f"{NS}-models-research", "Target": "/m2",
                 "VolumeOptions": {"Subpath": "../x"}}),
            "tmpfs mount type": lambda b, h: h["Mounts"].append({"Type": "tmpfs", "Target": "/t"}),
            "mount over the root": lambda b, h: h["Mounts"].append(
                {"Type": "volume", "Source": f"{NS}-models-research", "Target": "/"}),
            "gpu with more capabilities": lambda b, h: h.update(DeviceRequests=[
                {"Driver": "nvidia", "Capabilities": [["gpu", "utility", "compute", "video", "display"]], "Count": -1}]),
            "another device driver": lambda b, h: h.update(DeviceRequests=[{"Driver": "cdi", "Capabilities": [["gpu"]]}]),
            "device options": lambda b, h: h.update(DeviceRequests=[
                {"Driver": "nvidia", "Capabilities": [["gpu"]], "Options": {"x": "y"}}]),
            "writable root": lambda b, h: h.update(ReadonlyRootfs=False),
            "without no-new-privileges": lambda b, h: h.update(SecurityOpt=[]),
            "unconfined": lambda b, h: h.update(SecurityOpt=["no-new-privileges:true", "seccomp=unconfined"]),
            "sysctls": lambda b, h: h.update(Sysctls={"net.ipv4.ip_forward": "1"}),
            "runtime": lambda b, h: h.update(Runtime="runsc"),
            "volumes from": lambda b, h: h.update(VolumesFrom=[CONTAINER]),
            "pid limit off": lambda b, h: h.update(PidsLimit=-1),
            "root user": lambda b, h: b.update(User="0:0"),
            "root by name": lambda b, h: b.update(User="root"),
            "no user": lambda b, h: b.pop("User"),
            "root group": lambda b, h: b.update(User="1000:0"),
            "foreign image": lambda b, h: b.update(Image="alpine:3"),
            "foreign image id": lambda b, h: b.update(Image=OTHER_ID),
            "unknown image id": lambda b, h: b.update(Image="sha256:" + "f" * 64),
            "unknown top-level key": lambda b, h: b.update(Hostname="x"),
            "networking config": lambda b, h: b.update(NetworkingConfig={"EndpointsConfig": {"host": {}}}),
            "compose labels": lambda b, h: b["Labels"].update({"com.docker.compose.project": NS}),
            "another namespace": lambda b, h: b["Labels"].update({"loaf.luntu.namespace": "loaf"}),
            "not a worker": lambda b, h: b["Labels"].pop("loaf.research.worker"),
        }
        for case, change in cases.items():
            with self.subTest(case=case):
                self.changed(change)
        self.assertIn("privileged", self.changed(cases["privileged"]))
        self.assertIn("added capability", self.changed(cases["cap add"]))

    def test_the_prepare_bind_is_the_only_bind_and_needs_the_sources(self):
        body = bodies()["prepare"]
        create(body)
        two = copy.deepcopy(body)
        two["HostConfig"]["Mounts"].append(dict(two["HostConfig"]["Mounts"][0], Target="/second"))
        with self.assertRaises(Refused):
            create(two)
        with self.assertRaises(Refused):
            create(body, policy=Policy.runner({**ENV, "LOAF_LUNTU_SOURCES_HOST": ""}))

    def test_bodies_that_cannot_be_read_are_refused(self):
        train = json.dumps(bodies()["train"])
        for raw in (b"", b"[]", b"{", b"\xff", train.replace('"User"', '"User": "1000:1000", "User"', 1).encode(),
                    train.replace('"ShmSize": 2147483648', '"ShmSize": NaN').encode()):
            with self.subTest(raw=raw[:40]), self.assertRaises(Refused):
                create(raw)


class PolicyLimitTests(unittest.TestCase):
    """The audit's points: writable mounts, limits, scoped lists and links in the dataset sources (Issue 32)."""

    def refused(self, body, name="train"):
        with self.assertRaises(Refused) as caught:
            create(body)
        return caught.exception.reason

    def mount(self, volume, subpath=None, readonly=False, name="train"):
        body = copy.deepcopy(bodies()[name])
        body["HostConfig"]["Mounts"] = [template.volume_mount(volume, "/x", subpath=subpath, readonly=readonly)]
        return body

    # F3: only the folders that the template writes are writable; any folder may be read.
    def test_only_the_templates_folders_are_writable(self):
        models, training, datasets = f"{NS}-models-research", f"{NS}-models-training", f"{NS}-research-datasets"
        for volume, subpath in ((models, None), (models, "hub"), (models, ".promote-r4"), (datasets, "hub"),
                                (datasets, "accounts/alice/d1"), (training, None), (training, "ui/luntu/a/p/r"),
                                (training, "exports"), (training, "exports/.pending-x"), (datasets, None),
                                (datasets, "uploads/x")):
            with self.subTest(volume=volume, subpath=subpath, readonly=True):
                create(self.mount(volume, subpath, readonly=True))
        for volume, subpath in ((models, "hub"), (datasets, "accounts/alice/d1"), (training, "ui/luntu/a/p/r"),
                                (training, "exports")):
            with self.subTest(volume=volume, subpath=subpath):
                create(self.mount(volume, subpath))
        for volume, subpath in ((models, None), (training, None), (datasets, None), (datasets, "accounts"), (datasets, "accounts/alice"),
                                (datasets, "uploads/x"), (datasets, "accounts/alice/d1/sub"), (models, "tiny"),
                                (models, "hub/x"), (training, "ui"), (training, "luntu"), (training, "exports/kept"),
                                (training, "other")):
            with self.subTest(volume=volume, subpath=subpath, writable=True):
                self.assertIn("does not write", self.refused(self.mount(volume, subpath)))

    # The whole models volume goes only to the image's own rename and promotion scripts, exactly as they are.
    def test_only_the_fixed_scripts_write_the_whole_models_volume(self):
        for name in ("rename", "promote"):
            create(bodies()[name])
            cases = {"another script": lambda b, h: b["Cmd"].__setitem__(2, b["Cmd"][2] + "\n"),
                     "without isolation": lambda b, h: b.update(Cmd=["-c", b["Cmd"][2]]),
                     "another program": lambda b, h: b.update(Entrypoint=["sh"]),
                     "no program": lambda b, h: b.pop("Entrypoint"),
                     "another variable": lambda b, h: b["Env"].append("LD_PRELOAD=/models/x.so"),
                     "a network": lambda b, h: h.update(NetworkMode=f"{NS}_research-online"),
                     "another mount": lambda b, h: h["Mounts"].append(
                         template.volume_mount(f"{NS}-research-datasets", "/usr/lib/python3", readonly=True)),
                     "another target": lambda b, h: h["Mounts"][0].update(Target="/usr/lib")}
            for case, change in cases.items():
                body = copy.deepcopy(bodies()[name])
                change(body, body["HostConfig"])
                with self.subTest(name=name, case=case):
                    self.assertIn("does not write", self.refused(body))
        # A checkout without the scripts allows neither.
        with self.assertRaises(Refused):
            create(bodies()["rename"], policy=Policy.runner({**ENV, "LOAF_LUNTU_WORKERS_DIR": "/nonexistent"}))

    # F4: the template's limits are required and capped.
    def test_limits_are_required_and_capped(self):
        cases = {"no memory": lambda h: h.pop("Memory"), "more memory": lambda h: h.update(Memory=(8 << 30) + 1),
                 "no CPUs": lambda h: h.pop("NanoCpus"), "more CPUs": lambda h: h.update(NanoCpus=3 * 10 ** 9 + 1),
                 "no process limit": lambda h: h.pop("PidsLimit"), "more processes": lambda h: h.update(PidsLimit=4097),
                 "no shared memory limit": lambda h: h.pop("ShmSize"), "more shared memory": lambda h: h.update(
                     ShmSize=(2 << 30) + 1), "larger tmpfs": lambda h: h.update(Tmpfs={"/tmp": "rw,exec,size=9g"}),
                 "tmpfs without size": lambda h: h.update(Tmpfs={"/tmp": "rw,exec"}),
                 "second tmpfs size": lambda h: h.update(Tmpfs={"/tmp": "size=1g,size=99g"}),
                 "unlimited tmpfs": lambda h: h.update(Tmpfs={"/tmp": "size=0"}),
                 "second unlimited tmpfs": lambda h: h["Tmpfs"].update({"/dev/shm2": "rw"}),
                 "zero memory": lambda h: h.update(Memory=0)}
        for case, change in cases.items():
            body = copy.deepcopy(bodies()["train"])
            change(body["HostConfig"])
            with self.subTest(case=case), self.assertRaises(Refused):
                create(body)
        body = copy.deepcopy(bodies()["train"])
        body["HostConfig"].pop("Memory")
        # Without a configured limit (the host's memory unknown) the limit is not required.
        unlimited = Policy(NS, frozenset({WORKER}), frozenset(), frozenset({"none"}))
        decide(unlimited, "POST", f"/containers/create?name={NS}-luntu-x", json.dumps(
            {**body, "HostConfig": {**body["HostConfig"], "Mounts": []}}).encode(), inspect)

    # F5: a list names only this deployment's workers.
    def test_lists_are_scoped_to_this_deployment(self):
        policy = Policy.runner(ENV)
        decide(policy, "GET", LIST, b"", inspect)
        for target in ("/containers/json?all=1", "/containers/json?all=1&filters=%7B%7D",
                       "/containers/json?filters=%7B%22label%22%3A+%5B%22loaf.luntu.job%22%5D%7D",
                       "/containers/json?filters=%7B%22label%22%3A+%5B%22loaf.luntu.namespace%3Dloaf%22%5D%7D",
                       "/containers/json?filters=not-json",
                       "/containers/json?filters=%7B%22label%22%3A+%5B%22loaf.luntu.namespace%3D" + NS +
                       "%22%5D%2C+%22name%22%3A+%5B%22x%22%5D%7D"):
            with self.subTest(target=target), self.assertRaises(Refused):
                decide(policy, "GET", target, b"", inspect)

    # F6: the bind names a real folder in the sources, not a link out of them or to another folder.
    def test_links_in_the_sources_are_refused(self):
        create(bodies()["prepare"])
        for name in ("escape", "alias", "missing"):
            body = copy.deepcopy(bodies()["prepare"])
            body["HostConfig"]["Mounts"][0]["Source"] = f"{SOURCES}/{name}"
            with self.subTest(name=name):
                self.assertIn("source", self.refused(body))
        gone = Policy.runner({**ENV, "LOAF_LUNTU_SOURCES_HOST": "/nonexistent/sources"})
        body = copy.deepcopy(bodies()["prepare"])
        body["HostConfig"]["Mounts"][0]["Source"] = "/nonexistent/sources/manuals"
        with self.assertRaises(Refused):
            create(body, policy=gone)


def reader_of(data: bytes, limit=dockerproxy.MAX_HEAD) -> asyncio.StreamReader:
    reader = asyncio.StreamReader(limit=limit)
    reader.feed_data(data)
    reader.feed_eof()
    return reader


class HeadParserTests(unittest.IsolatedAsyncioTestCase):
    async def parse(self, data: bytes):
        return await dockerproxy.read_request(reader_of(data))

    async def refused(self, data: bytes, status=400):
        with self.assertRaises(Refused) as caught:
            await self.parse(data)
        self.assertEqual(caught.exception.status, status, caught.exception.reason)

    async def test_a_request_with_a_body(self):
        raw = b'POST /v1.45/containers/create?name=x HTTP/1.1\r\nHost: docker\r\nContent-Length: 2\r\n\r\n{}'
        request = await self.parse(raw + b"GET")
        self.assertEqual((request.method, request.target, request.body), ("POST", "/v1.45/containers/create?name=x", b"{}"))
        self.assertEqual(request.head + request.body, raw)
        self.assertFalse(request.upgrade)

    async def test_the_end_between_requests_is_no_request(self):
        self.assertIsNone(await self.parse(b""))
        await self.refused(b"GET /_ping HTTP/1.1\r\nHost: d")

    async def test_an_upgrade_is_seen(self):
        for header in (b"Upgrade: tcp", b"Connection: Upgrade"):
            request = await self.parse(b"POST /x HTTP/1.1\r\n" + header + b"\r\n\r\n")
            self.assertTrue(request.upgrade)

    async def test_heads_that_could_smuggle_are_refused(self):
        for raw in (b"GET /_ping HTTP/1.1\r\nX: a\nContent-Length: 5\r\n\r\n",
                    b"GET /_ping HTTP/1.1\r\nX: a\rContent-Length: 5\r\n\r\n",
                    b"GET /_ping HTTP/1.1\r\nContent-Length: 0\r\nContent-Length: 5\r\n\r\n",
                    b"POST /x HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
                    b"POST /x HTTP/1.1\r\nContent-Length: 2\r\nTransfer-Encoding: chunked\r\n\r\n{}",
                    b"POST /x HTTP/1.1\r\nExpect: 100-continue\r\nContent-Length: 2\r\n\r\n{}",
                    b"GET /_ping HTTP/1.1\r\nX: a\r\n folded\r\n\r\n",
                    b"GET /_ping HTTP/1.1\r\nBad Name: a\r\n\r\n",
                    b"GET /_ping HTTP/1.1\r\nContent-Length: +5\r\n\r\nhello",
                    b"GET /_ping HTTP/1.1\r\nContent-Length: \xb2\r\n\r\n",
                    b"GET /_ping HTTP/1.0\r\n\r\n", b"GET  /_ping HTTP/1.1\r\n\r\n", b"GET /_ping\r\n\r\n",
                    b"GET /_\x00ping HTTP/1.1\r\n\r\n", b"POST /x HTTP/1.1\r\nContent-Length: 10\r\n\r\nshort"):
            with self.subTest(raw=raw):
                await self.refused(raw)

    async def test_size_limits_fail_closed(self):
        await self.refused(b"POST /x HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % (dockerproxy.MAX_BODY + 1), 413)
        with self.assertRaises(Refused) as caught:
            await dockerproxy.read_request(reader_of(b"GET /" + b"a" * 200 + b" HTTP/1.1\r\n\r\n", limit=64))
        self.assertEqual(caught.exception.status, 431)


class ForwardingTests(unittest.IsolatedAsyncioTestCase):
    """The proxy between a client and a scripted Docker on unix sockets."""

    async def asyncSetUp(self):
        self.folder = tempfile.mkdtemp(prefix="dockerproxy-")
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.upstream_path, self.listen = os.path.join(self.folder, "docker.sock"), os.path.join(self.folder, "proxy.sock")
        self.received = bytearray()
        self.upstream = await asyncio.start_unix_server(self.docker, self.upstream_path)
        self.addAsyncCleanup(self.close, self.upstream)
        policy = Policy(NS, frozenset({WORKER}), frozenset(), frozenset({"none"}),
                        routes=(Route("GET", "/_ping"), Route("POST", "/attach", upgrade=True),
                                Route("POST", "/refuse", upgrade=True), Route("POST", "/load")))
        # Only /load takes a chunked body, as docker image load sends it.
        uploads = mock.patch.object(Policy, "uploads", lambda _, method, target: (method, target) == ("POST", "/load"))
        uploads.start()
        self.addCleanup(uploads.stop)
        self.proxy = dockerproxy.Proxy(policy, self.upstream_path)
        self.task = asyncio.ensure_future(dockerproxy.serve(self.proxy, self.listen))
        self.addCleanup(self.task.cancel)
        for _ in range(100):
            if os.path.exists(self.listen):
                break
            await asyncio.sleep(0.01)

    @staticmethod
    async def close(server):
        server.close()
        await server.wait_closed()

    # A scripted Docker: answers a ping; an attach switches at once and prints only after the client's input ended, like a
    # container that reads all of stdin first; /refuse does not switch and keeps the connection open for more requests.
    async def docker(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        self.received += head
        if head.startswith(b"POST /attach"):
            writer.write(b"HTTP/1.1 101 UPGRADED\r\nConnection: Upgrade\r\nUpgrade: tcp\r\n\r\n")
            await writer.drain()
            data = await reader.read()
            self.received += data
            writer.write(b"out:" + data)
        elif head.startswith((b"POST /refuse", b"POST /load")):
            if head.startswith(b"POST /refuse"):
                writer.write(b"HTTP/1.1 409 Conflict\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
            self.received += await reader.read()
            if head.startswith(b"POST /load"):
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        else:
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK")
            await writer.drain()
            # Docker keeps the connection for the next request until the client ends it.
            await reader.read()
        await writer.drain()
        writer.close()

    async def exchange(self, data: bytes, *, end_input=True) -> bytes:
        reader, writer = await asyncio.open_unix_connection(self.listen)
        writer.write(data)
        await writer.drain()
        if end_input:
            writer.write_eof()
        answer = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        return answer

    def test_the_socket_is_for_owner_and_group_only(self):
        self.assertEqual(os.stat(self.listen).st_mode & 0o777, 0o660)

    async def test_an_allowed_request_is_forwarded_as_it_came(self):
        request = b"GET /_ping HTTP/1.1\r\nHost: docker\r\nX-Odd:  kept  \r\n\r\n"
        self.assertEqual(await self.exchange(request), b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK")
        self.assertEqual(bytes(self.received), request)

    async def test_a_refused_request_never_reaches_docker(self):
        answer = await self.exchange(b"POST /containers/create HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}", end_input=False)
        self.assertTrue(answer.startswith(b"HTTP/1.1 403 Forbidden\r\n"), answer)
        self.assertIn("not among the calls", json.loads(answer.split(b"\r\n\r\n", 1)[1])["message"])
        self.assertEqual(bytes(self.received), b"")

    async def test_a_malformed_head_ends_the_connection(self):
        answer = await self.exchange(b"GET /_ping HTTP/1.1\r\nX: a\nContent-Length: 5\r\n\r\n", end_input=False)
        self.assertTrue(answer.startswith(b"HTTP/1.1 400 "), answer)
        self.assertEqual(bytes(self.received), b"")

    # The probe's bug: at the client's end of input the proxy closed both sides and the container's output was lost.
    async def test_the_end_of_input_of_a_stream_only_half_closes(self):
        answer = await self.exchange(b"POST /attach HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: tcp\r\n\r\nhello")
        self.assertTrue(answer.startswith(b"HTTP/1.1 101 UPGRADED"), answer)
        self.assertTrue(answer.endswith(b"out:hello"), answer)

    # After a refused switch, Docker would read the client's next bytes as requests that no policy has seen.
    async def test_bytes_after_a_refused_switch_never_reach_docker(self):
        answer = await self.exchange(b"POST /refuse HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: tcp\r\n\r\n"
                                     b"DELETE /containers/x HTTP/1.1\r\n\r\n")
        self.assertTrue(answer.startswith(b"HTTP/1.1 409 "), answer)
        self.assertNotIn(b"DELETE", bytes(self.received))

    async def test_a_chunked_upload_is_forwarded_without_what_follows_it(self):
        head = b"POST /load HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n"
        body = b"5\r\nhello\r\nA\r\n0123456789\r\n0\r\n\r\n"
        answer = await self.exchange(head + body + b"DELETE /containers/x HTTP/1.1\r\n\r\n")
        self.assertTrue(answer.startswith(b"HTTP/1.1 200 "), answer)
        self.assertEqual(bytes(self.received), head + body)

    async def test_chunks_that_could_smuggle_are_refused(self):
        head = b"POST /load HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n"
        for body in (b"5;ext=1\r\nhello\r\n0\r\n\r\n", b"-1\r\n", b"0\r\nTrailer: x\r\n\r\n", b"5\r\nhel"):
            with self.subTest(body=body):
                answer = await self.exchange(head + body)
                self.assertTrue(answer.startswith(b"HTTP/1.1 400 "), answer)
        answer = await self.exchange(b"GET /_ping HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n")
        self.assertTrue(answer.startswith(b"HTTP/1.1 400 "), answer)

    async def test_answers_to_earlier_requests_come_before_a_switch(self):
        answer = await self.exchange(b"GET /_ping HTTP/1.1\r\n\r\nPOST /attach HTTP/1.1\r\nConnection: Upgrade\r\n"
                                     b"Upgrade: tcp\r\n\r\nhello")
        self.assertRegex(answer, rb"(?s)^HTTP/1.1 200 .*OKHTTP/1.1 101 UPGRADED.*out:hello$")

    async def test_a_request_that_the_policy_cannot_read_is_refused(self):
        with mock.patch.object(Policy, "decide", side_effect=AttributeError("'list' object has no attribute 'get'")):
            answer = await self.exchange(b"GET /_ping HTTP/1.1\r\n\r\n", end_input=False)
        self.assertTrue(answer.startswith(b"HTTP/1.1 403 "), answer)
        self.assertEqual(bytes(self.received), b"")

    # Started as compose.yml does: the policies of the other module must raise this module's refusal.
    async def test_the_started_program_answers_a_refusal(self):
        listen = os.path.join(self.folder, "started.sock")
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "loaf.dockerproxy", "--client", "terminal", "--listen", listen, "--upstream",
            self.upstream_path, stderr=asyncio.subprocess.DEVNULL, env={**os.environ, "LOAF_NAMESPACE": NS})
        try:
            for _ in range(300):
                try:
                    reader, writer = await asyncio.open_unix_connection(listen)
                    break
                except OSError:
                    await asyncio.sleep(0.01)
            writer.write(b"GET /info HTTP/1.1\r\n\r\n")
            answer = await asyncio.wait_for(reader.read(), 5)
            writer.close()
        finally:
            process.terminate()
            await process.wait()
        self.assertTrue(answer.startswith(b"HTTP/1.1 403 "), answer)

    async def test_docker_out_of_reach_fails_closed(self):
        os.unlink(self.upstream_path)
        answer = await self.exchange(b"GET /_ping HTTP/1.1\r\n\r\n", end_input=False)
        self.assertTrue(answer.startswith(b"HTTP/1.1 502 "), answer)


# The proxies: the client's service, the volume of the socket between them, and the policy.
PROXIES = {"luntu-runner-proxy": ("luntu-runner", "luntu-runner-docker", "runner"),
           "luntu-guard-proxy": ("luntu-guard", "luntu-guard-docker", "guard"),
           "terminal-server-proxy": ("terminal-server", "terminal-server-docker", "terminal")}


# RUI-10, SYS-6: the host's Docker socket and the proxies' sockets in the Compose model.
@unittest.skipIf(yaml is None, "Install PyYAML to check the Compose model.")
class ComposeModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.services = compose(DATA / "compose.yml")["services"]

    @staticmethod
    def sources(service):
        for mount in service.get("volumes", []):
            yield (mount.split(":")[0], False) if isinstance(mount, str) else (mount.get("source"), mount.get("read_only", False))

    def test_only_the_proxies_hold_the_raw_socket(self):
        holders = {name for name, service in self.services.items()
                   if any(source == "/var/run/docker.sock" for source, _ in self.sources(service))}
        self.assertEqual(holders, set(PROXIES))
        # No overlay hands it out either.
        for path in sorted(DATA.glob("compose.*.yml")):
            with self.subTest(path=path.name):
                self.assertNotIn("docker.sock", path.read_text(encoding="utf-8"))

    def test_only_its_client_reaches_a_proxy_socket_and_only_read_only(self):
        for proxy, (client, volume, _) in PROXIES.items():
            with self.subTest(proxy=proxy):
                users = {name: read_only for name, service in self.services.items()
                         for source, read_only in self.sources(service) if source == volume}
                self.assertEqual(users, {proxy: False, client: True})
                self.assertEqual(self.services[client]["depends_on"][proxy]["condition"], "service_healthy")
        self.assertEqual(self.services["luntu-guard"]["environment"]["DOCKER_HOST"], f"unix://{dockerproxy.LISTEN}")
        self.assertEqual(self.services["terminal-server"]["environment"]["LOAF_TERMINAL_DOCKER_SOCKET"], dockerproxy.LISTEN)
        runner = self.services["luntu-runner"]
        self.assertEqual(runner["environment"]["LOAF_LUNTU_DOCKER_SOCKET"], dockerproxy.LISTEN)
        self.assertEqual(runner["user"], "1000:1000")
        self.assertNotIn("cap_add", runner)

    def test_a_proxy_has_no_network_and_no_privilege(self):
        for name, (_, _, client) in PROXIES.items():
            with self.subTest(proxy=name):
                self.check_proxy(self.services[name], client)

    def check_proxy(self, proxy, client):
        self.assertEqual(proxy["network_mode"], "none")
        self.assertNotIn("networks", proxy)
        self.assertNotIn("ports", proxy)
        self.assertTrue(proxy["read_only"])
        self.assertEqual(proxy["cap_drop"], ["ALL"])
        # The guard's proxy resolves links in folders that can belong to any user; it cannot write them.
        self.assertEqual(proxy.get("cap_add"), ["DAC_READ_SEARCH"] if client == "guard" else None)
        self.assertEqual(proxy["security_opt"], ["no-new-privileges:true"])
        # Root owns the host's socket; group 1000 is the runner's, which opens the proxy's socket.
        self.assertEqual(proxy["user"], "0:1000")
        self.assertEqual(proxy["command"], ["python3", "-m", "loaf.dockerproxy", "--client", client])
        self.assertEqual(proxy["environment"]["LOAF_DOCKER_PROXY_SOCKET"], dockerproxy.LISTEN)
        self.assertEqual(proxy["healthcheck"]["test"], ["CMD", "python3", "-m", "loaf.dockerproxy", "--ping"])

    def test_the_proxy_learns_what_the_runner_learns(self):
        policy_keys = {"LOAF_NAMESPACE", "LOAF_LUNTU_WORKER_IMAGE", "LOAF_LUNTU_MODELS_VOLUME", "LOAF_LUNTU_TRAINING_VOLUME",
                       "LOAF_LUNTU_DATASETS_VOLUME", "LOAF_LUNTU_LLM_NETWORK", "LOAF_RESEARCH_ONLINE_NETWORK",
                       "LOAF_LUNTU_PREPARE_IMAGE", "LOAF_LUNTU_SOURCES_HOST"}
        for path in sorted(DATA.glob("compose*.yml")):
            services = compose(path).get("services") or {}
            runner = (services.get("luntu-runner") or {}).get("environment") or {}
            proxy = (services.get("luntu-runner-proxy") or {}).get("environment") or {}
            with self.subTest(path=path.name):
                self.assertEqual({key: value for key, value in runner.items() if key in policy_keys},
                                 {key: value for key, value in proxy.items() if key in policy_keys})


if __name__ == "__main__":
    unittest.main()
