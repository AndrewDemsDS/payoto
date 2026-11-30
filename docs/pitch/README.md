# Pitch files

| File | What |
|---|---|
| `PAYOTO-Pitch.pptx` | The pitch deck: 9 slides. The demo video is embedded on slide 7. |
| `PAYOTO-Demo-Video.mp4` | The demo video, 1:46. |
| `PAYOTO-Demo-Video-nexus.mp4` | The same cut with two Nexus scenes (Atlas, Names) and shorter holds, 1:37. |
| `video-source/story.ts`, `video-source/Demo.tsx` | The scripts that made the video: the scenes and captions (`story.ts`), and how they are drawn (`Demo.tsx`). |

The deck, the videos and their sources are team-made and CC BY-SA 4.0 like the rest of the repository.
Names and marks of Jinius, Bank of Cyprus and 1bank belong to their owners.

## Making a video

`tools/demo-video` records the app with Playwright and renders it with Remotion. See its README.
The scenes in `video-source/` are the scripts for the cuts above. `tools/demo-video` holds a newer,
longer cut, so rendering it will not give these exact files.

## What the videos show

- An invoice with a promise date.
- The 3 options of whoever holds it.
- The split into a EUR 5,000 piece and a EUR 3,000 piece.
- Early payment by the bank.
- Paying the mill with a piece.
- One payment on the due date.
- The app's debt-circle animation.
- The buyer does not pay, and why the risk is low.
