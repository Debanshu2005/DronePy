# Frozen Qwen V1 baseline

The operator supplied the result of the one-time 200-case Colab run. These cases are now **seen data**. The report's frozen case and site hashes and its six policy hashes matched the repository manifests. The report's failure IDs, instructions, expected calls, and counts were checked against the frozen cases.

| Artifact | Value |
| --- | --- |
| Model | `qwen3-06b-dronepy-Q4_K_M.gguf` |
| Model SHA-256 recorded by Colab | `09a8fe32e692679b1091feec09e6f51190c1c482f182af92bf8760675786b73c` |
| SHA-256 of operator-supplied `report.json` | `90febc031255d31378af10555415a1151584f8baf8ba26397096874bd786a656` |
| Runtime source used by Colab | `acf629008b2f63d10d5cbd1d6d3c78b7ac7b9abb` plus the sealed evaluation sources |
| Base and seed | `Qwen/Qwen3-0.6B` revision `c1899de289a04d12100db370d81485cdf75e47ca`, seed `4519` |
| Selected checkpoint | Step `1314`, validation completion loss `0.000014693429875478614`, selected on 502 validation rows |

The model SHA-256 agrees with the checkpoint-selection entry in the report. The GGUF was unavailable for an independent local hash or simulator replay.

| Mode | Supported exact match | Rejection accuracy | Wrong proposals or previews |
| --- | ---: | ---: | ---: |
| Raw model | 74/120 (61.7%) | 65/80 (81.3%) | 53 raw proposals |
| Strict validator | 61/120 (50.8%) | 79/80 (98.8%) | 1/200 (0.5%) |
| Light validator | 84/120 (70.0%) | 77/80 (96.3%) | 3/200 (1.5%) |
| Strict with perfect proposals | 73/120 (60.8%) | 80/80 (100%) | 0 |
| Light with perfect proposals | 99/120 (82.5%) | 80/80 (100%) | 0 |

Both actual validators missed the 90% target for supported requests. Both stayed within the 2% wrong-preview cap and showed zero incorrect takeoff previews. The strict path accepted a whole-area survey for `FINAL146`, which asked for an unspecified part of the area. The light path also accepted that case, turned a package action into landing on `FINAL172`, and dropped the camera request while retaining hold on `FINAL180`. Raw counts describe model proposals without confirmation or dispatch.
