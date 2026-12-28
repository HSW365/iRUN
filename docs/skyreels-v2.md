# iRUN Movie Studio — SkyReels V2
Optional self-hosted diffusion-forcing model for moving action and narration shots. Official model: https://github.com/SkyworkAI/SkyReels-V2 ; checkpoint: Skywork/SkyReels-V2-DF-14B-540P. Review the upstream community license before commercial use. No paid inference API is invoked by the adapter, but hardware, power and hosting are not free. The ordinary GitHub-hosted CPU runner cannot run this GPU model.

## Local GPU activation
Install the upstream repository, requirements and model using its official instructions on a compatible NVIDIA GPU environment. The upstream 14B image-to-video reference reports about 43.4 GB peak VRAM for 540p; validate diffusion-forcing memory and performance on the actual machine before committing to a season. Keep your existing HF_TOKEN securely supplied for Z-Image start frames and LTX dialogue. Do not commit credentials.

From iRUN in a shell with the installed dependencies, set:
```sh
export IRUN_SKYREELS_DIR=/absolute/path/to/SkyReels-V2
export IRUN_SKYREELS_PYTHON=/absolute/path/to/skyreels/python
export IRUN_MOVIE_ENGINE=free
export IRUN_MOVIE_PARALLEL=1
python engine/movie.py hoodlum-soldier 1 out/ep01.mp4 --work ./work
```

SkyReels V2 creates silent motion, not synced dialogue. The existing LTX route remains in charge of dialogue; existing narration and cinematography pipeline remain unchanged. The adapter uses the official image-to-video generation CLI, records its model in each shot log, separates its cache, and relies on the existing cinema motion validation before any export. It fails rather than exporting a slideshow. Real GPU inference has not yet been tested. Do not enable public publishing until the episode is rendered and its exact final footage, audio, and identities have been reviewed.

## Hoodlum Soldier
The original 25-episode screenplay-based shot lists already exist in content/movie/hoodlum-soldier/episodes.json. Movie jobs go through .github/workflows/movie.yml. The existing reviewed release workflow targets @hsw365media01 and @hoodstar365 with channel verification and receipts. Use the existing unmodified approved release flow after inspecting finished footage. The local option does not automatically activate on GitHub-hosted CPU workflows.
