# Test run record

`loaf test --badges` writes dated suite reports here. The
[verification record](verification.md) describes verification scope and findings.

[Older entries](archive.tar.gz)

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

## 2026-12-06 16:58:33 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 574 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 482/482 |
| Open Terminal | 20/20 |

## 2026-12-06 16:50:06 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 573 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 481/481 |
| Open Terminal | 20/20 |

## 2026-12-06 16:43:45 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 572 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 480/480 |
| Open Terminal | 20/20 |

## 2026-12-06 16:37:58 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 570 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 478/478 |
| Open Terminal | 20/20 |

## 2026-12-06 16:36:23 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 570 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 478/478 |
| Open Terminal | 20/20 |

## 2026-12-06 16:32:49 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 570 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 478/478 |
| Open Terminal | 20/20 |

## 2026-12-06 16:29:04 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 570 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 478/478 |
| Open Terminal | 20/20 |

## 2026-12-06 16:25:38 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 570 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 476/478 |
| Open Terminal | 20/20 |

## 2026-12-06 15:33:27 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 567 cases and 71 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 475/475 |
| Open Terminal | 20/20 |

## 2026-12-06 14:38:42 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 553 cases and 69 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 463/463 |
| Open Terminal | 20/20 |

## 2026-12-06 14:08:33 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 552 cases and 68 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 463/463 |
| Open Terminal | 20/20 |

## 2026-12-06 13:37:19 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 553 cases and 68 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 13:32:51 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 553 cases and 68 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 13:23:30 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 552 cases and 67 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 12:54:48 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 549 cases and 64 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 12:47:47 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 549 cases and 64 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 12:45:22 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 549 cases and 64 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 12:39:35 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 548 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 11:50:20 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 548 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 11:47:32 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 548 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 11:41:25 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 548 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 464/464 |
| Open Terminal | 20/20 |

## 2026-12-06 11:34:52 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 547 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 463/463 |
| Open Terminal | 20/20 |

## 2026-12-06 11:32:56 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 547 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 463/463 |
| Open Terminal | 20/20 |

## 2026-12-06 11:24:50 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 547 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 463/463 |
| Open Terminal | 20/20 |

## 2026-12-06 11:21:46 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 547 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 463/463 |
| Open Terminal | 20/20 |

## 2026-12-06 11:17:18 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 546 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 462/462 |
| Open Terminal | 20/20 |

## 2026-12-06 11:10:24 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 546 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 462/462 |
| Open Terminal | 20/20 |

## 2026-12-06 00:48:33 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 544 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 460/460 |
| Open Terminal | 20/20 |

## 2026-12-06 00:46:45 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 543 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 459/459 |
| Open Terminal | 20/20 |

## 2026-12-06 00:24:57 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 540 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 456/456 |
| Open Terminal | 20/20 |

## 2026-12-05 16:24:01 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 551 cases and 9 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_RESEARCH_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 452/453 |
| Docker | 42/43 |
| Open Terminal | 20/20 |
| GPU inference | 6/6 |

## 2026-12-05 11:02:10 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 518 cases and 0 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `RUN_RESEARCH_TESTS=1`, `ALLOW_LEGACY_TERMINAL_BRIDGE=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 416/416 |
| Docker | 43/43 |
| Open Terminal | 27/27 |
| GPU inference | 6/6 |
| Model catalog | 1/1 |

## 2026-12-05 10:10:45 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 501 cases and 1 skip.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`, `ALLOW_LEGACY_TERMINAL_BRIDGE=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 411/411 |
| Docker | 43/43 |
| Open Terminal | 27/27 |
| GPU inference | 6/6 |
| Model catalog | 1/1 |

## 2026-12-04 14:45:29 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 490 cases and 62 skips.
Enabled test options were `RUN_CATALOG_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 406/406 |
| Open Terminal | 20/20 |
| Model catalog | 1/1 |

## 2026-12-04 14:38:28 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 489 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 405/405 |
| Open Terminal | 20/20 |

## 2026-12-04 14:36:45 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 489 cases and 63 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 404/405 |
| Open Terminal | 20/20 |

## 2026-12-03 00:16:50 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 456 cases and 21 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 372/372 |
| Docker | 37/37 |
| Open Terminal | 19/19 |

## 2026-12-03 00:08:24 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 461 cases and 1 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 372/372 |
| Docker | 43/43 |
| Open Terminal | 26/26 |
| GPU inference | 6/6 |
| Model catalog | 1/1 |

## 2026-12-02 23:42:10 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 458 cases and 10 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 370/371 |
| Docker | 43/43 |
| Open Terminal | 19/19 |
| GPU inference | 6/6 |

## 2026-12-02 23:23:29 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 444 cases and 56 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 368/368 |
| Open Terminal | 19/19 |

## 2026-12-02 22:51:24 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 441 cases and 56 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 365/365 |
| Open Terminal | 19/19 |

## 2026-12-02 04:57:08 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.2.
Unittest reported 427 cases and 0 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 349/349 |
| Docker | 37/37 |
| Open Terminal | 22/22 |
| GPU inference | 6/6 |
| Model catalog | 1/1 |

## 2026-12-02 04:44:48 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 416 cases and 54 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 346/346 |
| Open Terminal | 15/15 |

## 2026-12-02 04:44:12 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 416 cases and 54 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 345/346 |
| Open Terminal | 15/15 |

## 2026-12-02 04:31:43 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.5.
Unittest reported 425 cases and 0 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 347/347 |
| Docker | 37/37 |
| Open Terminal | 22/22 |
| GPU inference | 6/6 |
| Model catalog | 1/1 |

## 2026-12-02 04:19:56 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.2.
Unittest reported 426 cases and 0 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 349/349 |
| Docker | 43/43 |
| Open Terminal | 22/22 |
| Model catalog | 1/1 |

## 2026-12-02 04:13:45 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 416 cases and 54 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 346/346 |
| Open Terminal | 15/15 |

## 2026-12-02 04:06:47 +0100 — Test badge run

`loaf test --badges` passed on Linux with Python 3.13.5.
Unittest reported 416 cases and 54 skips.
All opt-in test options were disabled.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 346/346 |
| Open Terminal | 15/15 |

## 2026-12-02 03:44:46 +0100 — Test badge run

`loaf test --badges` failed on Linux with Python 3.13.2.
Unittest reported 418 cases and 0 skips.
Enabled test options were `RUN_DOCKER_TESTS=1`, `RUN_GPU_TESTS=1`, `RUN_CPU_TESTS=1`, `RUN_CATALOG_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1`, `RUN_MCPO_TESTS=1`.

| Group | Passed / executed |
| --- | ---: |
| CLI baseline | 347/347 |
| Docker | 37/37 |
| Open Terminal | 20/22 |
| Model catalog | 1/1 |
