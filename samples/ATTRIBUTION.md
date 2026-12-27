# Third-party audio attributions

The four WAV files in `app/static/demo/` (also copied to `samples/`) are public audio used only as prototype demo inputs. They are not recordings from a protected forest or evidence of illegal activity.

## ESC-50 clips (chainsaw, engine, forest ambience)

| Project file | Original ESC-50 file | Source sound | Author / credit | ESC-50 attribution |
| --- | --- | --- | --- | --- |
| `chainsaw_sector.wav` | `1-116765-A-41.wav` | [chainsaw.wav](https://freesound.org/people/UncleSigmund/sounds/116765/) | UncleSigmund | CC0 per ESC-50 LICENSE; part of ESC-10 |
| `engine_vehicle.wav` | `1-18527-A-44.wav` (tagged "engine"; the source is a garbage truck) | [garbage_truck.wav](https://freesound.org/people/tim.kahn/sounds/18527/) | tim.kahn (credited as Corsica_S in ESC-50) | CC-BY |
| `forest_ambience.wav` | `1-100038-A-14.wav` (tagged "chirping birds") | `saz_birds_hyena.wav`, Freesound sound 100038 | soundbytez | CC-BY |

- Dataset: **ESC-50: Dataset for Environmental Sound Classification**, Karol J. Piczak (2015), <https://github.com/karoldvl/ESC-50>.
- Citation: K. J. Piczak, "ESC: Dataset for Environmental Sound Classification," *Proceedings of the 23rd ACM Conference on Multimedia*, 2015, pp. 1015–1018. <https://doi.org/10.1145/2733373.2806390>.
- Dataset license: [Creative Commons Attribution-NonCommercial 3.0](https://creativecommons.org/licenses/by-nc/3.0/) (CC BY-NC 3.0). The ESC-10 subset is distributed under CC BY 3.0. Individual clip credits and license notes are in the [ESC-50 LICENSE file](https://github.com/karoldvl/ESC-50/blob/master/LICENSE).
- Modifications in this project: files were renamed only; the audio content is the ESC-50 5-second WAV clip as distributed. The Freesound pages for sounds 116765 and 18527 currently display CC BY 4.0; the Freesound page for sound 100038 was unavailable at the time of writing, so the ESC-50 LICENSE credit is the authoritative reference used here.
- **Non-commercial notice:** because these clips come from ESC-50, their use here is for prototype evaluation and non-commercial demonstration. Replace them with appropriately licensed recordings before commercial distribution.

## Gunshot clip (`gunshot_incident.wav`)

- Source: **UrbanSounds / urban_sounds_micro** dataset on Hugging Face, class `01_gunshot`, file `urban_sounds_micro/01_gunshot/shot556_29_ch01_180718_162104_16_.wav`.
- Dataset page: <https://huggingface.co/datasets/UrbanSounds/urban_sounds_micro> (published by UrbanSounds / Sensemakers Amsterdam).
- Dataset-declared license: [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) (as listed on the dataset page; the dataset card itself is empty).
- Modifications in this project: the 10-second source recording was trimmed to 3.9–6.7 seconds to isolate the impulsive blast, with 0.15-second fade-in and fade-out, and saved as 16-bit PCM WAV. It is an urban-style gunshot sample, not a recording from a forest or a poaching incident.

## YAMNet model

- Original model: **YAMNet** (AudioSet ontology, 521 classes), Google Research. The Hugging Face model card links to the [Kaggle YAMNet model](https://www.kaggle.com/models/google/yamnet/tensorFlow2/yamnet/1).
- ONNX conversion used here: [`zeropointnine/yamnet-onnx`](https://huggingface.co/zeropointnine/yamnet-onnx), declared license [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).
- Downloaded files are verified by SHA-256 in `scripts/download_model.py`; they are not committed to this repository.

## Software dependencies

Python packages are listed in `requirements.txt` and `requirements-dev.txt`; each package remains under its own license (for example FastAPI: MIT, uvicorn: BSD-3-Clause, ONNX Runtime: MIT, NumPy/SciPy: BSD-3-Clause, soundfile: BSD-3-Clause).

This project does not yet include a license file for its own source code.
