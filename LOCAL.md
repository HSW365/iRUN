# iRUN Edit Studio on one PC

Edit your own clips and audio with the existing iRUN timeline and FFmpeg renderer. The local mode uses SQLite and your disk. It makes no Supabase requests, needs no account key and runs without the internet after setup. It uses your computer's storage and processing power.

## Windows quick start

1. Install [Python 3.10 or newer](https://www.python.org/downloads/windows/) and [FFmpeg](https://ffmpeg.org/download.html) with both ffmpeg and ffprobe available on PATH. Use a build that includes libx264. Reopen your terminal and check with `py --version`, `ffmpeg -version` and `ffprobe -version`.
2. From the same GitHub revision as this guide, open [local_studio.py](engine/local_studio.py) and choose **Download raw file**. No repository clone is needed. Open Terminal in that download folder and run the following command.

       py -I local_studio.py

3. On first use the standalone launcher asks before installing Pillow and NumPy in its own environment if needed. It asks before downloading about 2.5 MB of public iRUN files including the editor, fonts and logo. It checks each file against a pinned Git revision. Keep the terminal open. A private link opens in your browser.
4. Import a trusted clip from your PC, place it on the timeline, select one export size for a short test and press **Render**. Open **Renders** to play or download the MP4. Use Ctrl+C in the terminal when finished. Launch again using the same command.

## Using a full checkout

Run these commands from the repository with your own Python virtual environment active and FFmpeg on PATH.

    python -m pip install "Pillow>=10" "numpy>=1.26"
    python engine/local_studio.py

The checkout uses the files already in the repository. It does not run the standalone download step. Test with `python tests/test_local_studio.py -v`. The render test creates a one-second synthetic clip locally.

## Storage and privacy

- The single-user server listens on 127.0.0.1 port 8765. Open only the private link printed on launch. Do not expose this port, forward it through a tunnel, share the URL or run the server on a shared machine. Only import trusted media. Each file can be up to 500 MB.
- The current timeline lives in this browser profile's local storage. Keep the same browser and avoid private browsing. Clearing site data clears the timeline. Job records, input copies and exports live in the iRUN-Local folder under your home directory. On Windows open `%USERPROFILE%\\iRUN-Local`. Allow room for intermediate video. Close the server before backing up this folder.
- Removing a job hides it from the list. It leaves media on disk for other edits. A stopped render can be retried on restart. Keep originals and completed exports. Do not place private files in this public repository.
- Existing cloud timelines and storage are separate. Import local copies of cloud media using the file picker. There is no automatic migration, cloud login, AI generation, publishing, payment or outreach in local mode. Hosted accounts, quotas, access controls and billing stay unchanged.
