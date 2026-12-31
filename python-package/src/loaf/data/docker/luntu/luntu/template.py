"""The worker template of Luntu's runner: configuration and the exact Docker container bodies. Pure, no aiohttp.

Every worker is created from `container_body`: pinned local image, read-only root, no capabilities,
`no-new-privileges`, non-root, no network unless it is the download worker or the export register worker on the
internal research-llm network, resource limits, labels (RUI-10, RUI-6, RUI-17).
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Sequence

from . import jobs, lotse
from .workers import source

WORKER_USER = "1000:1000"
LABEL_JOB = "loaf.luntu.job"
LABEL_WORKER = "loaf.research.worker"
LABEL_NAMESPACE = "loaf.luntu.namespace"
LABEL_TYPE = "loaf.luntu.type"
LABEL_ATTEMPT = "loaf.luntu.attempt"
LABEL_ACCOUNT = "loaf.luntu.account"
# T8: a training that waits for an earlier run or queues for the GPU is kept as a created, never started container whose
# label holds the job, so that it survives a restart of the runner.
LABEL_PARKED = "loaf.luntu.parked"
# On the record of a queued training: when it joined the queue, in nanoseconds. A waiting step has no such label.
LABEL_QUEUED = "loaf.luntu.queued"
# On a training container: the checkpoint of the earlier step that it started from, as JSON.
LABEL_RESULT = "loaf.luntu.result"
SWIFT_FOLDER = "/opt/loaf-swift"
EXPORT_QUANTIZATION = jobs.EXPORT_QUANTIZATION


@dataclass
class Config:
    namespace: str = "loaf"
    image: str = "loaf/swift:loaf"
    cpu_variant: bool = False
    models_volume: str = "loaf-models-research"
    training_volume: str = "loaf-models-training"
    datasets_volume: str = "loaf-research-datasets"
    gpus: str = "all"
    online: bool = False
    online_network: str = ""
    # The internal network and URL through which the export register worker reaches the serving Ollama (RUI-6, EXP-5).
    llm_network: str = ""
    llm_url: str = "http://ollama-offline:11434"
    key_file: str = "/run/secrets/luntu-runner-key"
    actor_key_file: str = "/run/secrets/luntu-actor-key"
    state: str = "/state"
    socket: str = "/var/run/docker.sock"
    memory: int = 0
    cpus: float = 0.0
    hf_endpoint: str = ""
    # The optional data-preparation worker: its image, and the host path of the dataset sources, whose subfolders it mounts.
    prepare_image: str = ""
    sources_host: str = ""
    # [luntu] lotse, and the digest of the Lotse copy in the training volume (LTS-1, LTS-7).
    lotse: bool = False
    lotse_digest: str = ""
    # The training backends of Lotse that an administrator switched on besides MS-SWIFT (trl, lotse, vllm), the pinned
    # TRL image ("" while none is built), and the host folder of the engine build, for the sentence of its state.
    lotse_backends: tuple = ()
    trl_image: str = ""
    lotse_engine_dir: str = "data/lotse-engine"

    def __post_init__(self):
        if not self.llm_network:
            self.llm_network = f"{self.namespace}_research-llm"

    @classmethod
    def from_env(cls, env=os.environ) -> "Config":
        namespace = env.get("LOAF_NAMESPACE", "loaf")
        return cls(
            namespace=namespace, image=env.get("LOAF_LUNTU_WORKER_IMAGE", f"loaf/swift:{namespace}"),
            cpu_variant=env.get("LOAF_LUNTU_WORKER_VARIANT", "cuda-slim") == "cpu",
            models_volume=env.get("LOAF_LUNTU_MODELS_VOLUME", f"{namespace}-models-research"),
            training_volume=env.get("LOAF_LUNTU_TRAINING_VOLUME", f"{namespace}-models-training"),
            datasets_volume=env.get("LOAF_LUNTU_DATASETS_VOLUME", f"{namespace}-research-datasets"),
            gpus=env.get("LOAF_RESEARCH_UI_GPUS", "all"), online=env.get("LOAF_RESEARCH_UI_ONLINE") == "true",
            online_network=env.get("LOAF_RESEARCH_ONLINE_NETWORK", ""),
            llm_network=env.get("LOAF_LUNTU_LLM_NETWORK", f"{namespace}_research-llm"),
            llm_url=env.get("LOAF_LUNTU_LLM_URL", "http://ollama-offline:11434"),
            key_file=env.get("LOAF_LUNTU_RUNNER_KEY_FILE", "/run/secrets/luntu-runner-key"),
            actor_key_file=env.get("LOAF_LUNTU_ACTOR_KEY_FILE", "/run/secrets/luntu-actor-key"),
            state=env.get("LOAF_LUNTU_STATE", "/state"), socket=env.get("LOAF_LUNTU_DOCKER_SOCKET", "/var/run/docker.sock"),
            memory=int(env.get("LOAF_LUNTU_WORKER_MEMORY") or default_memory()),
            cpus=float(env.get("LOAF_LUNTU_WORKER_CPUS") or max(1, (os.cpu_count() or 2) - 1)),
            hf_endpoint=env.get("HF_ENDPOINT", ""), prepare_image=env.get("LOAF_LUNTU_PREPARE_IMAGE", ""),
            sources_host=env.get("LOAF_LUNTU_SOURCES_HOST", ""), lotse=env.get("LOAF_RESEARCH_UI_LOTSE") == "true",
            lotse_digest=env.get("LOAF_LUNTU_LOTSE_DIGEST", ""),
            lotse_backends=tuple(x.strip() for x in env.get("LOAF_LUNTU_LOTSE_BACKENDS", "").split(",") if x.strip()),
            trl_image=env.get("LOAF_LUNTU_TRL_IMAGE", ""),
            lotse_engine_dir=env.get("LOAF_LUNTU_LOTSE_ENGINE_DIR", "data/lotse-engine"))

    def image_of(self, kind: str) -> str:
        """The pinned image of a backend's image kind: loaf/swift, or the TRL image; "" when this server has none."""
        return {"swift": self.image, "trl": self.trl_image}.get(kind, "")

    @property
    def cpu_mode(self) -> bool:
        return self.gpus == "none" or self.cpu_variant

    @property
    def device_ids(self) -> list[int] | None:
        """The assigned host GPU indices, sorted; None for all of them."""
        if self.gpus in ("all", "none", ""):
            return None
        return sorted({int(item) for item in self.gpus.split(",") if item.strip().isdigit()})


def default_memory() -> int:
    """Four fifths of the host's memory for one worker."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024 * 8 // 10
    except (OSError, ValueError):
        pass
    return 0


def container_body(config: Config, *, entrypoint: str, command: list[str], mounts: list[dict], labels: dict,
                   env: dict, network: str = "none", device_ids: Sequence[int] | None = (), tmpfs: str = "4g",
                   image: str | None = None, user: str = WORKER_USER) -> dict:
    """The fixed template of every worker; `device_ids` is None for all GPUs and empty for none (SYS-6, RUI-10)."""
    host: dict = {"ReadonlyRootfs": True, "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges:true"],
            "NetworkMode": network, "Tmpfs": {"/tmp": f"rw,exec,size={tmpfs}"}, "ShmSize": 2 << 30, "PidsLimit": 4096,
            "Mounts": mounts, "AutoRemove": False}
    if config.memory:
        host["Memory"] = config.memory
    if config.cpus:
        host["NanoCpus"] = int(config.cpus * 1e9)
    if device_ids is None or device_ids:
        host["DeviceRequests"] = [{"Driver": "nvidia", "Capabilities": [["gpu"]],
                                   **({"Count": -1} if device_ids is None else {"DeviceIDs": [str(i) for i in device_ids]})}]
    return {"Image": image or config.image, "User": user, "Entrypoint": [entrypoint], "Cmd": command, "WorkingDir": "/tmp",
            "Env": [f"{key}={value}" for key, value in {"HOME": "/tmp", **env}.items()],
            "Labels": {LABEL_WORKER: "1", LABEL_NAMESPACE: config.namespace, **labels}, "HostConfig": host,
            "NetworkDisabled": network == "none"}


def volume_mount(volume: str, target: str, *, subpath: str | None = None, readonly: bool = False) -> dict:
    mount = {"Type": "volume", "Source": volume, "Target": target, "ReadOnly": readonly}
    if subpath:
        mount["VolumeOptions"] = {"Subpath": subpath}
    return mount


# SYS-7, RES-2
def train_body(config: Config, job: dict, batch: dict, attempt: int, attempts: list, image_id: str,
               image: str | None = None) -> dict:
    """The container of a training step. `image` is the pinned image of the step's backend (loaf/swift without one);
    `image_id` its id, recorded in the run manifest."""
    if not config.cpu_mode and not batch["gpus"]:
        raise ValueError("no GPU is assigned to the job: a worker never falls back to the CPU on a GPU host")
    arguments = jobs.swift_arguments(job, batch)
    validation = arguments.get("val_dataset")
    inputs = list(job["datasets"]) + [value for value in (validation if isinstance(validation, list) else [validation])
                                      if isinstance(value, str)]
    spec = {"id": job["id"], "account": job["account"], "project": job["project"], "type": job["type"],
            "recipe": job.get("recipe"), "recipe_version": job.get("recipe_version"),
            "command": jobs.TRAIN_TYPES[job["type"]], "argv": jobs.argument_vector(arguments), "arguments": arguments,
            "inputs": inputs, "evaluation": jobs.evaluation_files(arguments), "model": job["model"], "attempt": attempt, "attempts": attempts, "batch": batch,
            "image_id": image_id, "lotse": lotse.worker_spec(job)}
    mounts = [volume_mount(config.models_volume, "/models", readonly=True),
              volume_mount(config.training_volume, "/out", subpath=f"ui/{jobs.run_folder(job)}")]
    for target, subpath in jobs.dataset_mounts(job):
        mounts.append(volume_mount(config.datasets_volume, target, subpath=subpath, readonly=True))
    if jobs.uses_checkpoint(job):
        mounts.append(volume_mount(config.training_volume, "/ckpt", subpath=f"ui/{jobs.source_folder(job)}", readonly=True))
    if job.get("resume"):
        mounts.append(volume_mount(config.training_volume, "/resume", subpath=f"ui/{jobs.resume_folder(job)}", readonly=True))
    env = {"LOAF_LUNTU_JOB": json.dumps(spec), "HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    if spec["lotse"]:
        # LTS-2: the volume's copy of Lotse and the plugins read-only, the account's statistics cache below ui/.
        mounts += lotse_mounts(config)
        mounts.append(volume_mount(config.training_volume, lotse.CACHE_PATH,
                                   subpath=f"ui/{lotse.cache_folder(job['account'])}"))
        env.update(lotse.worker_environment(job.get("lotse")))
    if batch["nproc"] > 1:
        env["NPROC_PER_NODE"] = str(batch["nproc"])
    if batch.get("memory_limits"):
        env["LOAF_GPU_MEMORY_LIMITS"] = json.dumps(batch["memory_limits"])
    devices = () if config.cpu_mode else sorted(batch["gpus"])
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: str(attempt)}
    return container_body(config, entrypoint="python3", command=["-I", "-c", source("train")], mounts=mounts,
                          labels=labels, env=env, device_ids=devices, **({"image": image} if image else {}))


def lotse_mounts(config: Config) -> list[dict]:
    """The training volume's lotse/ folder, read-only, for a training worker with Lotse modules and the manifest probe."""
    return [volume_mount(config.training_volume, lotse.MOUNT, subpath=lotse.VOLUME_FOLDER, readonly=True)]


def parked_body(config: Config, job: dict, queued: int | None = None) -> dict:
    """The record of a waiting or queued job: a container that is never started, without mounts, network or devices."""
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_PARKED: json.dumps(job, separators=(",", ":")),
              LABEL_ACCOUNT: job["account"], **({LABEL_QUEUED: str(queued)} if queued is not None else {})}
    return container_body(config, entrypoint="true", command=[], mounts=[], labels=labels, env={}, tmpfs="1m")


def download_body(config: Config, job: dict) -> dict:
    model = job["kind"] == "model"
    mounts = [volume_mount(config.models_volume if model else config.datasets_volume, "/target", subpath="hub")]
    request = {"kind": job["kind"], "repository": job["repository"], "revision": job.get("revision") or "main"}
    env = {"LOAF_LUNTU_DOWNLOAD": json.dumps(request), "HF_HUB_OFFLINE": "0", "TRANSFORMERS_OFFLINE": "0",
           "HF_DATASETS_OFFLINE": "0", **({"HF_ENDPOINT": config.hf_endpoint} if config.hf_endpoint else {})}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: "1"}
    return container_body(config, entrypoint="python3", command=["-I", "-c", source("download")], mounts=mounts,
                          labels=labels, env=env, network=config.online_network)




# RUI-10, RUI-15
def prepare_body(config: Config, job: dict, *, gpu: bool) -> dict:
    """The data-preparation worker: the dataprep image, one subfolder of the dataset sources read-only at /source, the
    new dataset's folder writable at /out, scratch space in memory, no network. The GPUs of `[luntu] gpus` only
    when `gpu` is true."""
    if not config.prepare_image or (not job.get("source_volume") and not config.sources_host):
        raise ValueError("data preparation is not configured")
    source_mount = (volume_mount(config.datasets_volume, "/source", subpath=f"uploads/{job['source']}", readonly=True)
                    if job.get("source_volume") else
                    {"Type": "bind", "Source": f"{config.sources_host.rstrip('/')}/{job['source']}", "Target": "/source",
                     "ReadOnly": True, "BindOptions": {"CreateMountpoint": False}})
    mounts = [source_mount,
              volume_mount(config.datasets_volume, "/out", subpath=f"accounts/{job['account']}/{job['dataset']}")]
    env = {"LOAF_DATAPREP_SOURCE": "/source", "LOAF_DATAPREP_OUT": "/out", "LOAF_DATAPREP_NAME": job["source"],
           "LOAF_DATAPREP_DEVICE": "cuda" if gpu else "cpu"}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: "1"}
    return container_body(config, entrypoint="python3", command=["/opt/loaf-dataprep/prepare.py"], mounts=mounts,
                          labels=labels, env=env, device_ids=config.device_ids if gpu else (), tmpfs="8g",
                          image=config.prepare_image)


# RUI-15: a generate job turns one text dataset into a messages dataset with a teacher model. Ollama chat models use
# the internal research-llm network; research models run swift infer in the GPU worker with no network.
def generate_body(config: Config, job: dict, *, image_id: str) -> dict:
    engine = job["engine"]
    mounts = [volume_mount(config.datasets_volume, "/out", subpath=f"accounts/{job['account']}/{job['dataset']}")]
    for target, subpath in jobs.dataset_mounts({"datasets": [job["source"]], "account": job["account"]}):
        mounts.append(volume_mount(config.datasets_volume, target, subpath=subpath, readonly=True))
    request = {"id": job["id"], "engine": engine, "source": job["source"], "model": job["model"], "out": "/out"}
    env = {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: "1"}
    if engine == "ollama":
        env.update({"LOAF_GENERATE_JOB": json.dumps(request), "LOAF_OLLAMA_URL": config.llm_url})
        return container_body(config, entrypoint="python3", command=["-I", "-c", source("generate")], mounts=mounts,
                              labels=labels, env=env, network=config.llm_network, device_ids=(), image=image_id)
    mounts.append(volume_mount(config.models_volume, "/models", readonly=True))
    request["backend"] = "transformers" if config.cpu_mode else "vllm"
    env["LOAF_GENERATE_JOB"] = json.dumps(request)
    devices = () if config.cpu_mode else config.device_ids
    return container_body(config, entrypoint="python3", command=["-I", "-c", source("generate")], mounts=mounts,
                          labels=labels, env=env, device_ids=devices, tmpfs="8g", image=image_id)


def export_options(job: dict) -> tuple[str, str | None]:
    """The quantization and optional MS-SWIFT template of an export job."""
    return job.get("quantization") or EXPORT_QUANTIZATION, job.get("template") or None


# RUI-17, EXP-5: the helper actions that prepare, discard or finish the pending export folder.
def export_helper_body(config: Config, job: dict, action: str) -> dict:
    if action not in ("prepare", "discard", "finish"):
        raise ValueError(f"unknown export helper action {action!r}")
    pending, folder = jobs.export_pending(job["name"]), jobs.export_folder(job["name"])
    if action == "finish":
        mounts = [volume_mount(config.training_volume, "/exports", subpath="exports")]
        request = {"action": action, "root": "/exports", "pending": pending, "folder": folder}
    else:
        # It checks the checkpoint in ui/ and writes only exports/.
        mounts = [volume_mount(config.training_volume, "/runs/ui", subpath="ui", readonly=True),
                  volume_mount(config.training_volume, "/runs/exports", subpath="exports")]
        from_job = ({"checkpoint": job["checkpoint"]} if job.get("checkpoint") is not None
                    else {"model": job["model"]})
        quantization, template = export_options(job)
        request = {"action": action, "root": "/runs/exports", "pending": pending, "folder": folder,
                   **from_job, "quantization": quantization, **({"template": template} if template else {})}
    env = {"LOAF_LUNTU_EXPORT": json.dumps(request)}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: action}
    return container_body(config, entrypoint="python3", command=["-I", "-c", source("export")], mounts=mounts,
                          labels=labels, env=env, device_ids=())


def export_prepare_body(config: Config, job: dict) -> dict:
    return export_helper_body(config, job, "prepare")


def export_discard_body(config: Config, job: dict) -> dict:
    return export_helper_body(config, job, "discard")


def export_finish_body(config: Config, job: dict) -> dict:
    return export_helper_body(config, job, "finish")


# EXP-2, EXP-3, EXP-4: the export converter runs without network or GPUs and sees ui/ and /models read-only; only its
# own pending folder below exports/ is writable.
def export_convert_body(config: Config, job: dict, *, image_id: str) -> dict:
    pending = jobs.export_pending(job["name"])
    mounts = [volume_mount(config.models_volume, "/models", readonly=True),
              volume_mount(config.training_volume, "/exports", subpath=f"exports/{pending}")]
    quantization, template = export_options(job)
    options = ["--quantization", quantization, *(["--template", template] if template else [])]
    if job.get("checkpoint") is not None:
        mounts.insert(1, volume_mount(config.training_volume, "/ui", subpath="ui", readonly=True))
        command = [f"{SWIFT_FOLDER}/export.py", job["checkpoint"], *options]
    else:
        command = [f"{SWIFT_FOLDER}/export.py", "--model", job["model"], *options]
    env = {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: "convert"}
    return container_body(config, entrypoint="python3", command=command, mounts=mounts, labels=labels, env=env,
                          device_ids=(), image=image_id)


# RUI-6, EXP-5: registration joins only the internal research-llm network, writes only the pending folder and reads the
# exports history read-only so that it can refuse kept or foreign models.
def export_register_body(config: Config, job: dict) -> dict:
    pending = jobs.export_pending(job["name"])
    mounts = [volume_mount(config.training_volume, "/exports", subpath=f"exports/{pending}"),
              volume_mount(config.training_volume, "/history", subpath="exports", readonly=True)]
    env = {"LOAF_LUNTU_EXPORT_NAME": job["name"], "LOAF_EXPORT_ROOT": "/history",
           "LOAF_EXPORT_PENDING": "/exports", "LOAF_OLLAMA_URL": config.llm_url,
           "LOAF_LUNTU_JOB_ACCOUNT": str(job.get("account") or ""),
           "LOAF_LUNTU_JOB_ADMIN": "1" if job.get("admin") else "0"}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: "register"}
    return container_body(config, entrypoint="python3", command=["-I", f"{SWIFT_FOLDER}/register.py"], mounts=mounts,
                          labels=labels, env=env, network=config.llm_network, device_ids=())


# G4: the helper creates, discards or publishes the hidden staging folder of a research model promotion. It has no
# network and no capabilities; the models volume is mounted at /models and is owned by the worker user.
def promote_helper_body(config: Config, job: dict, action: str) -> dict:
    if action not in ("prepare", "discard", "finish"):
        raise ValueError(f"unknown promote helper action {action!r}")
    request = {"action": action, "root": "/models", "staging": f".promote-{job['id']}", "name": job["name"]}
    mounts = [volume_mount(config.models_volume, "/models")]
    env = {"LOAF_LUNTU_PROMOTE": json.dumps(request)}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: action}
    return container_body(config, entrypoint="python3", command=["-I", "-c", source("promote")], mounts=mounts,
                          labels=labels, env=env, device_ids=())


# G4: the promotion worker sees the models and ui/ read-only and writes only the job's staging folder at /out.
def promote_convert_body(config: Config, job: dict, *, image_id: str) -> dict:
    staging = f".promote-{job['id']}"
    mounts = [volume_mount(config.models_volume, "/models", readonly=True),
              volume_mount(config.models_volume, "/out", subpath=staging),
              volume_mount(config.training_volume, "/ui", subpath="ui", readonly=True)]
    command = [f"{SWIFT_FOLDER}/promote.py", job["checkpoint"], "--name", job["name"]]
    env = {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: "convert"}
    return container_body(config, entrypoint="python3", command=command, mounts=mounts, labels=labels, env=env,
                          device_ids=(), image=image_id, tmpfs="8g")


# RUI-19: a checkpoint/base evaluation reads ui/ and models read-only, writes only its evaluation folder, and reaches
# Ollama through the fixed evaluate worker on research-llm.
def evaluate_body(config: Config, job: dict, *, image_id: str) -> dict:
    mounts = [volume_mount(config.models_volume, "/models", readonly=True),
              volume_mount(config.training_volume, "/ui", subpath="ui", readonly=True),
              volume_mount(config.training_volume, "/eval", subpath=f"ui/luntu/evaluations/{job['id']}")]
    request = {key: job.get(key) for key in ("id", "target_kind", "checkpoint", "model", "base_model", "models",
                                             "mode", "limit", "dataset_name")}
    env = {"LOAF_EVALUATE_JOB": json.dumps(request), "LOAF_OLLAMA_URL": config.llm_url,
           "HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    labels = {LABEL_JOB: job["id"], LABEL_TYPE: job["type"], LABEL_ATTEMPT: "evaluate"}
    devices = () if job.get("mode") != "text" or config.cpu_mode else config.device_ids
    return container_body(config, entrypoint="python3", command=[f"{SWIFT_FOLDER}/evaluate.py"], mounts=mounts,
                          labels=labels, env=env, network=config.llm_network, device_ids=devices, tmpfs="8g",
                          image=image_id)
