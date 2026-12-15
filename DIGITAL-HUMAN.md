# iRUN Digital Human LIVE

Open [Digital Human LIVE](digital-human.html) from the owner dashboard. This is the iRUN WebRTC client, not a hosted model or an EMMA/Nuplex clone.

## Worker installation
Use a dedicated, access-controlled GPU machine. The open-source LiveTalking framework is available at https://github.com/lipku/LiveTalking (Apache-2.0 framework). Follow its current README-EN.md for Python/CUDA, model weights, FFmpeg, avatar preparation and TTS dependencies. Review each model, weight, voice and asset's separate commercial-use terms before commercial deployment. A MuseTalk-capable GPU is recommended. No paid account is required by this client, but compute, networking and electricity may cost money.

Prepare an original or authorized avatar and assign its worker avatar ID. Configure the worker's TTS and LLM (for Truth Be Told, use a clearly disclosed AI portrayal grounded in Scripture; do not represent the avatar as the historical Jesus or as divine). Start the worker with its documented WebRTC transport and selected model, e.g. after preparing a compatible MuseTalk avatar:
```sh
python app.py --transport webrtc --model musetalk --avatar_id YOUR_PREPARED_AVATAR_ID
```

Place it behind HTTPS with authentication/access controls, origin restrictions, session/rate limits, and appropriate ICE/TURN configuration. The current client sends no authentication credentials: use an owner-only network or access-controlled gateway compatible with browser WebRTC before connecting. Do not expose an unprotected worker to the Internet or place keys in the static page.

## Integration contract
POST /offer receives SDP type, SDP and optional avatar ID. Returns SDP type, SDP and sessionid. The client negotiates receive-only audio/video tracks. POST /human receives sessionid, text, type (chat or echo), interrupt:true. The worker performs inference and sends synchronized media. See upstream web/client.js, server/rtc_manager.py and server/routes.py. Browser speech recognition is optional and is not equivalent to full-duplex voice or visual reasoning.

## Acceptance checklist
- Start worker, connect from desktop and mobile, and confirm genuine incoming video and audio tracks.
- Ask a new question, verify the response is generated and lip-synced, then send another question while speaking and verify interruption.
- Test microphone permission, voice recognition, reconnect and disconnect; verify tracks and sessions close.
- Verify clean OBS view and audio capture before publishing. OBS capture is manual; no platform broadcast or guest integration is installed.
- Verify original Jesus likeness, authorized voice, biblical citations, AI disclosure, privacy, moderation and production load before connecting Truth Be Told users.
- Measure time to first audible response, audiovisual sync, session stability and compute cost. EMMA-quality full-duplex timing, facial reactions to user audio/video, and shared livestream chat are future engineering work, not implemented here.
