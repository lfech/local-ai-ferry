"""The test suites of loaf test: their order, their runtime scores and the README badges that count them."""

from typing import NamedTuple


# One high-level suite. Its selectors name the low-level suites, test modules or test classes.
class Group(NamedTuple):
    title: str
    badge: str
    # Rough runtime of one test in seconds on the reference host.
    score: float
    selectors: tuple[str, ...]


# The functional groups hold the unit tests and run first. A test there finishes within two seconds on the reference
# host. The end-to-end groups are skipped without their [tests] switch and run last. A class with opt-in tests holds only
# opt-in tests and belongs to an end-to-end group. The order of these tables decides only between equal runtimes;
# testing.grouped_suites() runs the shortest group, suite and test first.
FUNCTIONAL_GROUPS = (
    Group("Configuration and credentials", "cli", 0.03, (
        "test_acceleration.AccelerationTests", "test_secrets", "test_vault", "test_config")),
    Group("Setup, deployment and cleanup", "cli", 0.05, (
        "test_testdeps", "test_deployment", "test_cleanup", "test_cleanup_dist", "test_locks", "test_setup", "test_readiness")),
    Group("Command line", "cli", 0.03, (
        "test_launcher", "test_integrations", "test_completion", "test_docker.CommandRunnerTests")),
    Group("Models", "cli", 0.03, ("test_models", "test_docker.ModelScratchTests")),
    Group("WebUI, Open Terminal and MCPO", "cli", 0.03, (
        "test_open_webui_filter", "test_terminal_server.TerminalServerSettingsTests",
        "test_terminal_server.ProvisionerTests", "test_terminal_server.RunnerTests", "test_mcpo.McpoDefinitionTests", "test_packagelocks",
        "test_mcpo_docker", "test_mcpo_payload", "test_mcpo_runtime")),
    Group("Research and insight", "cli", 0.05, ("test_host_commands", "test_research", "test_training", "test_swift_export", "test_luntu_gate", "test_guard", "test_commands", "test_backups", "test_interrupted_import",
                                                 "test_luntu_autobatch", "test_luntu_backend", "test_luntu_runner", "test_dockerproxy",
                                                 "test_dataprep.RouteTests", "test_dataprep.CorpusTests",
                                                 "test_dataprep.LibreOfficeTests", "test_dataprep.ConvertDocumentTests",
                                                 "test_dataprep.PrepareFlowTests",
                                                 "test_dataprep.JobAndTemplateTests",
                                                 "test_dataprep.ImageFilesTests")),
    Group("Archives and resources", "cli", 0.04, ("test_resources", "test_transfer", "test_restore_destinations",
                                           "test_restore_secrets")),
    Group("Packaging and documentation", "cli", 0.05, (
        "test_documentation", "test_release", "test_requirements", "test_signing", "test_signing_executable", "test_testing_runner", "test_package")),
    # Tests that no table names, such as those of another checkout.
    Group("Other checkout tests", "cli", 0.03, ()),
)
END_TO_END_GROUPS = (
    Group("Model catalog", "core", 0.05, ("test_catalog",)),
    Group("Open WebUI accounts", "core", 4.0, ("test_docker_native_accounts.WebUINativeAccountsTests",)),
    Group("Docker and Debian package workflows", "core", 2.0, (
        "test_acceleration.AccelerationDockerTests", "test_docker.ComposeContractTests",
        "test_docker.BuiltImageTests", "test_docker.ShellHelperTests", "test_docker.DockerTests", "test_debian",
        "test_package.WorkflowPreviewTests")),
    Group("Terminal and web search configuration", "optional", 0.5, ("test_docker.OptionalServiceContractTests",)),
    Group("OpenLIT accounts", "optional", 27.0, ("test_docker_native_accounts.OpenLITNativeAdministratorTests",)),
    Group("MCPO workflow", "optional", 75.0, ("test_mcpo.McpoWorkflowTests",)),
    Group("Open Terminal workflows", "optional", 30.0, ("test_terminal_server.TerminalServerDockerTests",)),
    Group("Model serving and transfer on CPU", "inference", 25.0, ("test_docker_gpu.CpuModelWorkflowTests",)),
    Group("Model serving and transfer on GPU", "inference", 25.0, ("test_docker_gpu.GpuModelWorkflowTests",)),
    Group("Research worker workflow", "research", 120.0, ("test_docker_swift", "test_luntu_runner.LuntuCpuEndToEndTests",
                                                               "test_luntu_runner.LuntuGpuEndToEndTests",
                                                               "test_dataprep.DataprepCpuTests", "test_dataprep.DataprepGpuTests")),
    Group("Browser workflow", "browser", 80.0, ("test_browser_workflow",)),
)
SELECTORS = {selector: (group, priority) for group in (*FUNCTIONAL_GROUPS, *END_TO_END_GROUPS)
             for priority, selector in enumerate(group.selectors)}


# The group of a test class and the class's place in the table.
def find_group(case: type) -> tuple[Group, int]:
    module = case.__module__.rsplit(".", 1)[-1]
    return SELECTORS.get(f"{module}.{case.__name__}") or SELECTORS.get(module) or (FUNCTIONAL_GROUPS[-1], 0)
