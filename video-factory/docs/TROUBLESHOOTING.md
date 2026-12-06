# Troubleshooting

First look at **Error Log** in the dashboard — most messages explain themselves.
Most problems are fixed by pressing **Retry / Resume** on the episode: it continues
from the step that failed without paying again for finished steps.

| What you see | What it means | What to do |
|---|---|---|
| "Windows protected your PC" when starting | Normal for downloaded scripts | **More info → Run anyway** |
| Black window closes immediately | Something failed during setup | Right-click **Start Factory.bat → Edit** is *not* needed; instead open the folder, click the address bar, type `cmd`, press Enter, type `"Start Factory.bat"` and press Enter to see the message |
| "Python was installed… start again" | Windows needs a fresh window | Double-click **Start Factory.bat** again |
| "Package installation failed" | Internet dropped during first set-up | Check internet; delete the `.venv` folder; start again |
| Banner "No Gemini API key yet" | Key not saved | Settings → paste key → Save |
| "API key not valid" | Wrong/partial key pasted | Copy the key again with the copy icon in AI Studio, paste in Settings |
| "plan doesn't include this model (free tier)" | Billing not switched on | aistudio.google.com → your key → **Set up billing** |
| "Monthly budget … reached" | Your spending cap stopped production | Settings → raise the cap, then Retry |
| HTTP 429 / "quota" messages that keep coming back | Too many requests to Google at once | Wait 10 minutes; the Factory retries automatically |
| Episode status **review** | A check failed or a fact couldn't be verified | Open the episode: the reasons are listed at the top. Watch it, then **Approve**, **Remake** (new script/pictures/voice) or **Reject** |
| "Subtitles match narration" failed | The AI voice skipped or changed words | The Factory re-records automatically once; if it still fails, choose **Remake → New narration** |
| Mascot looks different | Description changed | Series page → **Create new mascot sheet** |
| Rendering is slow | Big videos on a slow PC | Normal: about 1–3 minutes for a Short, 10–25 minutes for a long episode. Close other programs |
| "No space left" / render fails at the end | Disk full | Delete old episodes in the Queue (Delete button) or free disk space |
| YouTube "Not connected" / "sign-in expired" | Token expired (every 7 days in Testing mode) | YouTube page → **Connect**. To stop it expiring: Google Auth Platform → Audience → **Publish app** |
| "Access blocked: app has not completed verification" | Your Gmail isn't a test user | Google Auth Platform → Audience → Test users → add your Gmail |
| Uploaded videos stuck as private | YouTube locks uploads from unaudited API projects | Apply for an API audit (see INSTALL.md step 5) or change visibility in YouTube Studio |
| "Thumbnail not set" | YouTube only allows custom thumbnails on verified channels | Verify at youtube.com/verify, then upload the thumbnail in YouTube Studio |
| Dashboard won't open | The Factory window was closed | Double-click **Start Factory.bat**; or open http://127.0.0.1:8765 |
| Port already in use | The Factory is already running | Use the existing window/browser tab |

## Starting completely fresh (keeps your videos)

Close the Factory, delete the `.venv` folder, double-click **Start Factory.bat**.

## Resetting everything

Close the Factory and delete the `data` folder (this deletes all episodes and the
database). Your series templates in `series` are kept.
