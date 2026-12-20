# SwingTrainer

A golf swing coach that runs on your own PC. Film your swing from behind with your phone, and it tracks your body, finds the faults, picks your best swing and shows you what to work on. No account and no subscription, and your videos stay on your computer.

![Home screen: latest session, what to work on next, and the best swing](docs/home.jpg)

> This is a hobby project. It measures **body position** from one camera. It doesn't track the club or the ball, and it doesn't replace a coach.

## What it does

- **Splits long clips.** Film several swings in one video and each one is cut out and analyzed.
- **Stars your best swing** of each upload, and says why it was best and what changed around it.
- **Finds common faults**: over the top, hips moving toward the ball, losing posture, head dipping or rising, bent lead arm, and more.
- **Draws the fix on your video** as a solid green body, next to an animated drill built from your own body positions.
- **Checks your drills.** Say which drill you filmed. It checks each rep, then whether your full swings got better since.
- **Compares** two swings matched by position, or two whole sessions from different days.
- **Works from your phone** on the same Wi-Fi: send videos and look through everything in the browser.

| One swing | Show me the feel |
|---|---|
| ![Swing page with skeleton, best-swing card and faults](docs/swing.jpg) | ![Green body over the swing, with an animated pump drill](docs/feel.jpg) |

**Compare two swings at the same moment**

![Two swings side by side at impact](docs/compare.jpg)

**On the phone**

<img src="docs/phone-home.jpg" width="260" alt="Phone home screen"> <img src="docs/phone-drill.jpg" width="260" alt="Choosing a drill on the phone">

## Setup

You need **Python 3.11** and about 1 GB of free space. It was built and tested on Windows 11. Mac and Linux are untested.

Clone or download this repository, open PowerShell in its folder, and run:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe get_model.py
.\.venv\Scripts\python.exe app.py
```

`get_model.py` downloads Google's body-tracking model (about 30 MB). You only need to run it once.

**Try it:** press **Add videos** and pick `demo/two-swings.mp4`. After about half a minute (longer on a slow PC) you should have two swings in one session.

If the window doesn't open, run the server by itself and go to <http://127.0.0.1:8765> in your browser. This is also the way to try it on Mac or Linux (use `.venv/bin/python` there).

```powershell
.\.venv\Scripts\python.exe app.py --server
```

To start it without a console window, make a shortcut to `.venv\Scripts\pythonw.exe app.py` that starts in the project folder.

## Filming

- Put the phone **directly behind you, looking down the target line**, at about hand height. Keep your whole body in the frame.
- Use a tripod or lean the phone on something. It has to stay still.
- Use **Slo-mo** at 120 or 240 fps if you can. 30 fps works, but there are few frames near impact.
- iPhone slo-mo sent through the browser's photo picker arrives as a slowed-down 30 fps copy. Positions are still measured, but tempo isn't. Copy the original file to the PC to get tempo.
- Left-handed? Turn it on in Settings (the gear).

## Using it from your phone

1. Keep SwingTrainer open on the PC, with the phone on the same Wi-Fi.
2. Press **Connect phone** and scan the QR code. The code contains a private key, so don't share it or post a screenshot of it.
3. If the page doesn't load, allow Python through Windows Firewall on **private** networks.

To reach your PC from the range, a private network such as [Tailscale](https://tailscale.com) on both devices should work. The app looks for a Tailscale address, but that part hasn't been tested yet.

## Privacy and security

- Your videos and results are stored in the `data` folder: a SQLite database plus a folder per swing. SwingTrainer doesn't upload them anywhere.
- The body tracking uses Google's MediaPipe. It processes video on your PC, but [it sends performance and usage metrics to Google](https://developers.google.com/edge/mediapipe/solutions/privacy).
- Other devices see nothing without the key. Settings, the QR code and permanent deletion only work on the PC itself.
- To disconnect every phone, close the app and delete `data/phone_key.txt`.
- To block other devices completely, start it with `--host 127.0.0.1`.
- **Don't open its port to the internet.** It uses plain HTTP and is meant for your home network or a private one like Tailscale.

## How it works

1. **Split** (`clips.py`): a quick pass tracks the body several times a second and looks for the hands going up, down through the ball and up again. FFmpeg cuts out each swing.
2. **Track** (`analyze.py`): [MediaPipe Pose](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker) finds 33 body points in every frame, which are then smoothed over time.
3. **Find the positions**: setup, halfway back, top, halfway down, impact and finish come from how the hands move.
4. **Measure**: distances are in *torso-lengths*, so how far away the camera is doesn't matter much. For example, "over the top" compares where the hands come down with where they went back, at the same height.
5. **Score and compare** (`progress.py`): each number has a good range, and the score drops the further you are outside it.
6. **Show the fix** (`static/feel.js`): the fault is taken out of your own tracked body, and the result is drawn over the video.

| File | What it's for |
|---|---|
| `app.py` | Starts the server and opens the window |
| `server.py` | Web server (FastAPI), phone access, background queue |
| `analyze.py` | Tracking, swing positions, measurements, faults, video drawing |
| `clips.py` | Finding and cutting swings in long videos |
| `drills.py` | Drill reps, checks and limits |
| `progress.py` | Scores, best swing, trends, comparisons |
| `store.py` | Database and files |
| `static/` | The interface: plain HTML, CSS and JavaScript, no build step |

You can also analyze one video from the command line. Add `--lefty` for a left-handed golfer. Results go to `output/`.

```powershell
.\.venv\Scripts\python.exe analyze.py "C:\path\to\swing.mov"
```

## Limits to know about

- One camera can't see depth well. Turn and elbow angles are rough estimates.
- The club, the ball and the clubface aren't tracked.
- The good ranges and drill limits are first guesses, not taken from a study. Drill checking hasn't been tested on real drill footage yet. You can change the limits in `progress.py` and `drills.py`.
- The green body and the animated drill show the motion to feel. They aren't a measured perfect swing.
- Most measurements only make sense from behind. Face-on videos get a warning.

## Credits

- Demo clip and screenshots: made from [Suvichaya Vinijchaitham Golf Swing Slow Mo 2026](https://commons.wikimedia.org/wiki/File:Suvichaya_Vinijchaitham_Golf_Swing_Slow_Mo_2026.webm) by Hut2026 on Wikimedia Commons, released under [CC0](https://creativecommons.org/publicdomain/zero/1.0/). The scores and faults shown are automatic demo output, not a judgment of the golfer, who has no connection to this project.
- Body tracking: [MediaPipe](https://github.com/google-ai-edge/mediapipe) by Google.

## License

[MIT](LICENSE). The demo clip is CC0. The Python packages and the body-tracking model have their own licenses.
