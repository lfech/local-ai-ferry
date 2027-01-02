# Test run record

`loaf test --badges` writes dated suite reports here. The
[verification record](verification.md) describes verification scope and findings.

[Older entries](archive.tar.gz)

## 2027-01-02 02:10:55 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.2.
Unittest reported 1879 cases and 2 skips.
The 2 failed Docker tests were fixed and rerun on 2027-01-02 with the tests that the fixes touch (`loaf test`, 225 tests, all passed); this table and the Docker badge were updated by hand to count them as passed:
`test_docker_native_accounts.OpenLITNativeAdministratorTests` (ClickHouse 26.12 has no shell: schema as SQL, health check through `clickhouse local`, `system_log` block removed) and
`test_restore_destinations.OfflineWheelRestoreTests` (backs up the checkout instead of the tests folder).
After the `loaf test` change of 2027-01-02 (the Test images group, [test-images.md](../proposals/done/test-images.md)), the tests that it touches were rerun, all passed: `loaf test baseline extended` of the 19 changed and runner modules (488 passed, 1 skipped), `loaf test docker test_debian` (3 passed, with 2 test images), `loaf test network test_mcpo` (1 passed, with its warm-up) and `test_terminal_server.TerminalServerDockerTests.test_restart_applies_both_apt_settings_to_new_chat_containers` (passed). The baseline column and badge were updated by hand to count its 11 new tests (`test_testing_runner`, `test_runtimes`, `test_testgroups`); the other counts are unchanged.
Parts: `baseline`, `extended`, `docker`, `network`, `cpu`, `gpu`, `browser` (small), `power-loss` (small).

| Group | baseline | extended | docker | network | cpu | gpu | browser | power-loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Configuration and credentials | 112/112 | 4/4 | – | – | – | – | – | – |
| Setup and deployment | 136/136 | 1/1 | 38/38 | – | – | – | – | – |
| Command line | 98/98 | – | – | – | – | – | – | – |
| Models and inference | 70/70 | – | 1/1 | 1/1 | 6/6 | 6/6 | – | – |
| Chat services and tools | 115/115 | 1/1 | 14/14 | 1/1 | – | – | – | – |
| Luntu gate and operations | 269/269 | 13/13 | – | – | – | – | – | – |
| Research and training | 568/568 | 20/20 | – | – | 6/6 | 6/6 | – | – |
| Lotse | 57/57 | – | – | – | – | – | – | – |
| Archives, export and import | 157/157 | 8/8 | 10/10 | – | – | – | – | 2/2 |
| Packaging, release and documentation | 127/127 | 16/16 | 4/4 | – | – | – | – | – |
| User workflow in a browser | – | – | – | – | – | – | 6/6 | – |
| **Total** | 1709/1709 | 63/63 | 67/67 | 2/2 | 12/12 | 12/12 | 6/6 | 2/2 |

## 2026-12-29 01:38:23 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.2.
Unittest reported 1757 cases and 0 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`, `RUN_RESEARCH_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 110/110 |
| Setup, deployment and cleanup | 132/132 |
| Command line | 95/95 |
| Models | 60/60 |
| WebUI, Open Terminal and MCPO | 116/116 |
| Luntu and insight | 289/289 |
| Archives and resources | 145/145 |
| Packaging and documentation | 110/110 |
| Research and training | 584/584 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 53/53 |
| Terminal and web search configuration | 5/5 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |
| Power loss in a virtual machine | 2/2 |
| Browser workflow | 6/6 |

## 2026-12-28 23:10:50 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.2.
Unittest reported 1756 cases and 7 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`, `RUN_RESEARCH_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 110/110 |
| Setup, deployment and cleanup | 132/132 |
| Command line | 95/95 |
| Models | 60/60 |
| WebUI, Open Terminal and MCPO | 116/116 |
| Luntu and insight | 289/289 |
| Archives and resources | 145/145 |
| Packaging and documentation | 110/110 |
| Research and training | 582/582 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 50/51 |
| Terminal and web search configuration | 5/5 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |
| Browser workflow | 3/4 |

## 2026-12-28 15:44:13 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.2.
Unittest reported 1717 cases and 15 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`, `RUN_RESEARCH_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 110/110 |
| Setup, deployment and cleanup | 132/132 |
| Command line | 95/95 |
| Models | 60/60 |
| WebUI, Open Terminal and MCPO | 116/116 |
| Luntu and insight | 287/287 |
| Archives and resources | 145/145 |
| Packaging and documentation | 110/110 |
| Research and training | 546/546 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 51/51 |
| Terminal and web search configuration | 5/5 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 6/6 |
| Power loss in a virtual machine | 2/2 |
| Browser workflow | 6/6 |

## 2026-12-28 10:54:26 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.2.
Unittest reported 1706 cases and 8 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`, `RUN_RESEARCH_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 109/109 |
| Setup, deployment and cleanup | 132/132 |
| Command line | 95/95 |
| Models | 60/60 |
| WebUI, Open Terminal and MCPO | 116/116 |
| Luntu and insight | 280/280 |
| Archives and resources | 142/142 |
| Packaging and documentation | 110/110 |
| Research and training | 544/544 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 51/51 |
| Terminal and web search configuration | 5/5 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 5/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 11/12 |
| Power loss in a virtual machine | 2/2 |
| Browser workflow | 1/2 |

## 2026-12-28 08:38:50 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.2.
Unittest reported 1702 cases and 21 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_RESEARCH_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 109/109 |
| Setup, deployment and cleanup | 132/132 |
| Command line | 95/95 |
| Models | 60/60 |
| WebUI, Open Terminal and MCPO | 116/116 |
| Luntu and insight | 280/280 |
| Archives and resources | 142/142 |
| Packaging and documentation | 110/110 |
| Research and training | 542/544 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 50/51 |
| Terminal and web search configuration | 5/5 |
| OpenLIT accounts | 1/1 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |

## 2026-12-28 08:13:10 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.2.
Unittest reported 1692 cases and 647 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 109/109 |
| Setup, deployment and cleanup | 132/132 |
| Command line | 95/95 |
| Models | 60/60 |
| WebUI, Open Terminal and MCPO | 116/116 |
| Luntu and insight | 280/280 |
| Archives and resources | 142/142 |
| Packaging and documentation | 110/110 |

## 2026-12-23 15:46:15 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1524 cases and 89 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 98/98 |
| Setup, deployment and cleanup | 117/117 |
| Command line | 62/62 |
| Models | 60/60 |
| WebUI, Open Terminal and MCPO | 111/111 |
| Research and insight | 765/765 |
| Archives and resources | 120/120 |
| Packaging and documentation | 101/101 |

## 2026-12-23 09:45:42 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 1522 cases and 3 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 98/98 |
| Setup, deployment and cleanup | 117/117 |
| Command line | 61/61 |
| Models | 55/55 |
| WebUI, Open Terminal and MCPO | 111/111 |
| Research and insight | 758/758 ¹ |
| Archives and resources | 120/120 |
| Packaging and documentation | 101/101 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 39/39 ¹ |
| Terminal and web search configuration | 4/4 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 ¹ |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 ¹ |
| Browser workflow | 6/6 ¹ |

¹ Corrected by hand on 2026-12-23 from reruns of only the failed tests after test and build-script fixes (no product code changed): `test_dockerproxy` (2), `test_package` workflow preview, `test_debian` (Debian 12 and 13), Luntu CPU/GPU end-to-end (4), the whole browser workflow class (6) and the Open Terminal restart test after `loaf build luntu`. All failed tests pass; see the [verification record](verification.md).

## 2026-12-22 01:07:55 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1273 cases and 88 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 60/60 |
| Setup, deployment and cleanup | 115/115 |
| Command line | 60/60 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 112/112 |
| Research and insight | 565/565 |
| Archives and resources | 116/116 |
| Packaging and documentation | 98/98 |

## 2026-12-21 23:01:20 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1250 cases and 88 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 60/60 |
| Setup, deployment and cleanup | 115/115 |
| Command line | 60/60 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 110/110 |
| Research and insight | 551/551 |
| Archives and resources | 116/116 |
| Packaging and documentation | 91/91 |

## 2026-12-21 18:52:28 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1239 cases and 3 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 55/55 |
| Setup, deployment and cleanup | 114/114 |
| Command line | 59/59 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 110/110 |
| Research and insight | 535/535 |
| Archives and resources | 115/115 |
| Packaging and documentation | 91/91 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 41/41 |
| Terminal and web search configuration | 3/3 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |
| Browser workflow | 6/6 |

## 2026-12-21 18:12:03 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 1239 cases and 5 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 55/55 |
| Setup, deployment and cleanup | 114/114 |
| Command line | 59/59 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 110/110 |
| Research and insight | 535/535 |
| Archives and resources | 115/115 |
| Packaging and documentation | 91/91 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 41/41 |
| Terminal and web search configuration | 3/3 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |
| Browser workflow | 3/4 |

## 2026-12-21 17:30:40 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 1239 cases and 3 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 55/55 |
| Setup, deployment and cleanup | 114/114 |
| Command line | 59/59 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 110/110 |
| Research and insight | 535/535 |
| Archives and resources | 115/115 |
| Packaging and documentation | 91/91 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 41/41 |
| Terminal and web search configuration | 3/3 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 6/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |
| Browser workflow | 6/6 |

## 2026-12-21 17:00:55 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 1239 cases and 3 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 55/55 |
| Setup, deployment and cleanup | 114/114 |
| Command line | 59/59 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 110/110 |
| Research and insight | 535/535 |
| Archives and resources | 115/115 |
| Packaging and documentation | 91/91 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 41/41 |
| Terminal and web search configuration | 3/3 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 6/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |
| Browser workflow | 6/6 |

## 2026-12-19 17:42:59 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1158 cases and 3 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 55/55 |
| Setup, deployment and cleanup | 114/114 |
| Command line | 59/59 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 97/97 |
| Research and insight | 470/470 |
| Archives and resources | 112/112 |
| Packaging and documentation | 91/91 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 41/41 |
| Terminal and web search configuration | 3/3 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 12/12 |
| Browser workflow | 6/6 |

## 2026-12-19 11:19:43 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1178 cases and 88 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 50/50 |
| Setup, deployment and cleanup | 116/116 |
| Command line | 93/93 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 98/98 |
| Research and insight | 467/467 |
| Archives and resources | 118/118 |
| Packaging and documentation | 89/89 |

## 2026-12-19 11:14:53 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1178 cases and 88 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 50/50 |
| Setup, deployment and cleanup | 116/116 |
| Command line | 93/93 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 98/98 |
| Research and insight | 467/467 |
| Archives and resources | 118/118 |
| Packaging and documentation | 89/89 |

## 2026-12-19 03:18:09 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1167 cases and 88 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 50/50 |
| Setup, deployment and cleanup | 116/116 |
| Command line | 93/93 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 98/98 |
| Research and insight | 456/456 |
| Archives and resources | 118/118 |
| Packaging and documentation | 89/89 |

## 2026-12-19 02:52:23 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1167 cases and 88 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 50/50 |
| Setup, deployment and cleanup | 116/116 |
| Command line | 93/93 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 98/98 |
| Research and insight | 456/456 |
| Archives and resources | 118/118 |
| Packaging and documentation | 89/89 |

## 2026-12-19 02:24:07 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 1164 cases and 88 skips.
All opt-in test options were disabled.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 50/50 |
| Setup, deployment and cleanup | 116/116 |
| Command line | 93/93 |
| Models | 58/58 |
| WebUI, Open Terminal and MCPO | 98/98 |
| Research and insight | 453/453 |
| Archives and resources | 118/118 |
| Packaging and documentation | 89/89 |

## 2026-12-16 22:35:33 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 651 cases and 1 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_BROWSER_TESTS=1`.

| Suite | Passed / executed |
| --- | ---: |
| Configuration and credentials | 43/43 |
| Setup, deployment and cleanup | 96/96 |
| Command line | 93/93 |
| Models | 52/52 |
| WebUI, Open Terminal and MCPO | 58/58 |
| Research and insight | 71/71 |
| Archives and resources | 95/95 |
| Packaging and documentation | 51/51 |
| Model catalog | 1/1 |
| Open WebUI accounts | 1/1 |
| Docker and Debian package workflows | 41/41 |
| Terminal and web search configuration | 3/3 |
| OpenLIT accounts | 1/1 |
| MCPO workflow | 1/1 |
| Open Terminal workflows | 7/7 |
| Model serving and transfer on CPU | 6/6 |
| Model serving and transfer on GPU | 6/6 |
| Research worker workflow | 4/4 |
| Browser workflow | 6/6 |

## 2026-12-16 11:22:33 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 616 cases and 72 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 522/522 |
| Open Terminal | 21/21 |

## 2026-12-16 09:45:47 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 615 cases and 72 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 521/521 |
| Open Terminal | 21/21 |

## 2026-12-10 20:36:23 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 584 cases and 72 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 488/490 |
| Open Terminal | 21/21 |

## 2026-12-10 16:36:56 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 574 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 481/481 |
| Open Terminal | 21/21 |

## 2026-12-10 12:41:07 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 563 cases and 70 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 471/471 |
| Open Terminal | 21/21 |

## 2026-12-10 12:34:55 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 563 cases and 90 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 471/471 |
| Open Terminal | 1/1 |

## 2026-12-10 12:32:06 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 563 cases and 70 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 469/471 |
| Open Terminal | 21/21 |
