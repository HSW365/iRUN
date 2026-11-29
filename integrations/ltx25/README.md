# iRUN LTX-2.5 Video Studio Integration

This module provides a server-side adapter for LTX-2.5 generation. It does NOT copy Lightricks model weights or reproduce their model architecture. It connects iRUN to the official LTX API, with an optional self-hosted deployment later.

## Features planned
- Text-to-video and image-to-video
- Fast / Pro model selection
- 720p through 4K, portrait/landscape/square aspect ratios
- Multi-shot prompt workflow and audio-video generation where supported
- Job status polling and output handling
- Subscriber credits, rate limits, and server-side key storage

## Configuration
Set LTX_API_KEY on the server only. Never expose it in frontend JavaScript.
Configure your server route to call the official API: https://docs.ltx.io/
