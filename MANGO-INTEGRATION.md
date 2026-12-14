# iRUN + MANGO (local-first)

iRUN remains the sales, content and workflow engine; MANGO is the communications console. No new paid AI provider is required by this bridge.

## Run
Start MANGO locally with its API key, then in the iRUN repo run:
- `python engine/mango_bridge.py draft --trade HVAC` (free deterministic draft)
- `python engine/mango_bridge.py draft --trade HVAC --local-ai` (optional existing local Ollama-compatible server; set IRUN_LOCAL_MODEL to a locally installed, suitably licensed model)
- `python engine/mango_bridge.py import-leads reviewed.csv` (dry run)
- `python engine/mango_bridge.py import-leads reviewed.csv --apply` (requires MANGO_API_KEY; writes to local MANGO)

CSV columns: company,phone,contact,reviewed,do_not_contact. Only reviewed=yes and do_not_contact=no records with international E.164 telephone numbers are accepted. Review the existing iRUN suppression list before selecting any record; do not treat public listing or email permission as SMS or automated-call consent. MANGO starts every imported contact without SMS consent. No automatic outbound call or SMS is implemented. Human-review any AI output.

## Independent AI capability roadmap (not installed)
- Language, sales drafts and summarization: local models via Ollama-compatible runtime.
- Speech recognition: Whisper-compatible local runtime.
- Speech synthesis: locally licensed TTS, with consent for any voice reproduction.
- Search and knowledge retrieval: local embeddings and index.
- Video/audio production: existing iRUN tooling plus FFmpeg-compatible processing.
- CRM and orchestration: existing iRUN engine with MANGO's reviewed contact pipeline.

Model weights and runtimes must be installed separately and their licenses checked. Local computing, storage, bandwidth, hosting, carrier connectivity and phone numbers can cost money. No commercial AI API credentials are required by the bridge. No deployment, scheduled job, or change to existing email/social campaigns is made by these additions.
