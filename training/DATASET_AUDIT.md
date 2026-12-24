# External dataset audit

Unique instructions are distinct, case-sensitive strings in the source instruction field. For the scene-based dataset, the task text after the scene separator is counted separately. The samples below describe actual rows in paraphrase. IEEE DataPort did not expose its rows without sign-in.

| Dataset | Size and unique instructions | License | Decision |
| --- | --- | --- | --- |
| [selectorseb/drone_function_calling_dataset](https://huggingface.co/datasets/selectorseb/drone_function_calling_dataset) | 10 rows, 10 unique instructions, 1.05 kB downloaded data | No license declared at revision `13231ce` | Exclude. The repository contains the CSV and Git attributes, with no reuse license. |
| [tor24/drone-flight-instruction-classification](https://huggingface.co/datasets/tor24/drone-flight-instruction-classification) | 10 rows, 10 unique instructions, 3.29 kB repository | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Exclude all 10. Labels describe climb, descent, forward movement, and left or right rotation. Climb alone is insufficient evidence of takeoff. |
| [edoardochiavazza/drone-datasets](https://huggingface.co/datasets/edoardochiavazza/drone-datasets) | 1,203,158 rows, 898,032 unique full instructions, 20 unique unit-specific task strings. Dataset card lists 298 MB repository size. | No license declared at revision `53ccd8a` | Exclude. The inputs describe simulation state, and the outputs include local movement targets and orbit steps. Several outputs resemble DronePy calls but are simulator decisions absent from the user's instruction. |
| [IEEE DataPort 30K Swarm Drone Command Generation Dataset](https://doi.org/10.21227/nq1q-2n54) | 30,000 reported rows. Unique count unverified. | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) on the [DataPort record](https://ieee-dataport.org/documents/30k-swarm-drone-command-generation-dataset) | Exclude pending row access. DataPort requires sign-in for files. The [author's companion repository](https://github.com/WakumaAyanaJifar/PrivLLMSwarm) describes the dataset and has no public release assets or command files. |
| [CLINC OOS / CLINC150](https://github.com/clinc/oos-eval) | 23,700 rows, 23,695 unique instructions in [`data_full.json`](https://raw.githubusercontent.com/clinc/oos-eval/master/data/data_full.json) | [CC BY 3.0 Unported](https://github.com/clinc/oos-eval/blob/master/LICENSE) | Exclude. Its virtual-assistant intents have no corresponding registered flight function. |

## Sample rows

**selectorseb, all 10 in source order.** (1) Land at the base, (2) launch to an altitude of fifty metres, (3) set the travel speed to fifteen kilometres an hour, (4) ask the vehicle to become an elephant, (5) advance by ten metres, (6) flash a red LED, (7) request a picture, (8) ask about obstacle sensing, (9) ask the drone to dance, (10) request that the drone follow the speaker. [Dataset viewer](https://huggingface.co/datasets/selectorseb/drone_function_calling_dataset)

**tor24, all 10 in source order.** (1) Gain altitude to ten metres, (2) reduce altitude gently, (3) advance by twenty metres, (4) yaw forty-five degrees counterclockwise, (5) yaw clockwise at a fast rate, (6) gain more height, (7) lower the vehicle with care, (8) continue straight ahead at a steady pace, (9) make a gradual left turn, (10) spin clockwise. [Dataset viewer](https://huggingface.co/datasets/tor24/drone-flight-instruction-classification)

**Chiavazza, first 10 centimetre test rows in source order.** All ten have the same stated task of approaching a pedestrian to a two-metre standoff. The simulator's answer is (1) take off, (2) search, then move with these local positional offsets in centimetres (3) `(2083, 0, 35)`, (4) `(1983, 0, 15)`, (5) `(1883, 0, 0)`, (6) `(1783, 0, 0)`, (7) `(1683, 0, 0)`, (8) `(1583, 0, 0)`, (9) `(1483, 0, 0)`, (10) `(1383, 0, 0)`. [Dataset card](https://huggingface.co/datasets/edoardochiavazza/drone-datasets) · [Pinned test split](https://huggingface.co/datasets/edoardochiavazza/drone-datasets/blob/53ccd8a25f969d5af05b41e5c774d3a41570c506/data/cm/test.jsonl)

**IEEE DataPort.** Ten source samples are unavailable without access to the file. The landing page documents the fields, and the accompanying paper gives an illustrative example of a sensor observation paired with a coordinate, speed, and formation command. That illustration cannot verify a released row. [DataPort record](https://ieee-dataport.org/documents/30k-swarm-drone-command-generation-dataset) · [Paper, methodology](https://arxiv.org/html/2512.06747v1#S3.SS4)

**CLINC, first 10 entries in the out-of-scope training split.** (1) A bank's overdraft charge, (2) the reason powers precede multiplication, (3) the right windshield-wiper size, (4) the location of a car's dipstick, (5) the price of one Apple share, (6) the process for making glue, (7) stories from the user's local area, (8) which U.S. state is biggest, (9) the present direction of the market, (10) which airline is most popular. [CLINC source data](https://raw.githubusercontent.com/clinc/oos-eval/master/data/data_full.json)

## Training corpus

The [synthetic JSONL](examples/function_calls_synthetic_train.jsonl) contains 4,000 unique instructions. It has 2,480 supported examples, including 1,050 ordered sequences, and 1,520 rejections. The only call labels are `takeoff`, `goto_place`, `survey_area`, `hold`, `rtl`, and `land`. A rejection is an empty call list. Numeric takeoff heights and units appear in the instruction, and takeoff arguments stay empty in every model response.

The generator uses independently written phrases and fictitious saved names. It reads the evaluation sets only to exclude normalized exact text collisions. Verification found zero overlap with the 248-case legacy holdout, 300 reviewed cases, and 72 development cases. The files stayed unchanged. All 4,000 rows loaded and formatted with the existing trainer, and an independent rebuild reproduced the corpus. No model training or evaluation inference ran.

```powershell
python -u -B -m training.function_call_corpus --output training/examples/function_calls_synthetic_train.jsonl
```
