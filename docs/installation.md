# Install and run SentinelFusion

Use the `NIDS` workspace and an existing x86-64 Ubuntu WSL2 distro. The project keeps the Python environment and application state on the Linux filesystem.

## Set up dependencies

From Ubuntu in the project directory:

~~~bash
cd "/mnt/c/New folder/Projects/NIDS"
bash scripts/setup-wsl.sh
export UV_PROJECT_ENVIRONMENT="$(bash scripts/setup-wsl.sh --print-env)"
uv_bin="$(bash scripts/setup-wsl.sh --print-uv)"
export PATH="$UV_PROJECT_ENVIRONMENT/bin:$PATH"
sentinelfusion doctor --json
~~~

From Windows PowerShell, `.\scripts\setup.ps1` delegates the base setup to Ubuntu. Pass `-Distribution NAME` for a different existing distro. The Bash and PowerShell setup checks can verify a previously installed lock offline using `--check` or `-Check`. The pinned interpreter is Python 3.15.2. The setup also supports the verified Python 3.14 fallback.

For training and the optional CPU detector:

~~~bash
"$uv_bin" sync --locked --group ml --extra vision-cpu
~~~

For CUDA, use a separate Linux-local virtual environment with the `vision-cuda` extra. The CPU and CUDA extras are mutually exclusive. See [GPU profiles](gpu-training.md).

Compile the dashboard from the workspace with Node 24 and npm. Use a WSL Node installation or run the equivalent `npm.cmd --prefix frontend ci` and `npm.cmd --prefix frontend run build` in Windows PowerShell.

~~~bash
npm --prefix frontend ci
npm --prefix frontend run build
~~~

## Start and pair

### Windows Wi-Fi launcher

On this laptop, double-click **Start SentinelFusion Wi-Fi.cmd** in the project directory. The launcher starts the local service in Ubuntu from `~/projects/NIDS` with host Wi-Fi capture selected, or reuses the running dashboard. It opens Windows Chrome and displays a single-use code valid for ten minutes. Enter that code only if the dashboard asks. Closing the launcher leaves the service running. Use **Stop Windows monitor** to end capture. If a running dashboard already has monitoring stopped, select the adapter again there. After WSL shuts down, use the launcher to start a new session.

### Prepared WSL checkout

If an older dashboard is still running on port 8000, use Ctrl+C in its terminal before starting this build. In Ubuntu run

~~~bash
cd ~/projects/NIDS
bash scripts/run-local.sh live
~~~

In a second Ubuntu terminal run

~~~bash
cd ~/projects/NIDS
bash scripts/run-local.sh pair
~~~

Open [localhost on port 8000](http://localhost:8000/) in Windows Chrome and enter the code. The live preset loads the installed XGBoost checkpoint, enables experimental model selection and loads the configured vision detector. The camera activates only after Start and browser permission.

1. Under **Network activity**, click **Choose Windows adapter**, select your own active adapter (such as **Wi-Fi**) and click **Start Windows monitor**. Receive and transmit rates come from the entire selected adapter. Use **Stop Windows monitor** to finish.
2. Open the paired dashboard in Windows Chrome. For the first installation, open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked** and select `C:\New folder\Projects\NIDS\agents\chrome_activity`. From the dashboard tab, open the **SentinelFusion site sharing** extension, click **Start sharing** and accept the tab permission if prompted. Visit a website, then switch back to see the last shared hostname for up to 90 seconds. **Stop sharing** ends the session.
3. Under **Intrusion detection**, select a model. With a compatible Windows capture installation, opt in to **Score host TCP/UDP flows** when starting the adapter. The Windows provider needs Dumpcap and Npcap. On a machine without them, choose **Offline replay → Run archived replay** to inspect actual model decisions. [Network coverage](network-monitoring.md)

If the extension is already installed, open `chrome://extensions` and reload **SentinelFusion site sharing** to load version 1.3.0. Open its popup. When prompted, choose **Start sharing** from the paired dashboard. A successful popup shows the dashboard address and confirmation time. On a shareable site it also shows the confirmed hostname, with either **Hostname only** or aggregate page counters. Each server restart ends website sharing. Click **Start sharing** again from the paired dashboard when prompted. Use **Check connection** to verify it again. Port 8000 is the default. To use a different port or a dashboard-issued token, open **Connection options**. Leave **Manual pairing options** closed during normal use. Creating or replacing a token disconnects the current extension. If the dashboard says **Pair this browser**, enter a fresh code from the Windows launcher in the same Chrome profile before starting site sharing.

To choose the adapter in the terminal, run `bash scripts/run-local.sh windows-interfaces`, then `bash scripts/run-local.sh live --windows-interface "Wi-Fi"` with its exact name. Add `--windows-flows` to also request flow capture on that adapter.

### Inspect traffic and alerts

To check a website, first choose **Start sharing** in the extension on the paired dashboard. Switch to the site and open the extension there. Choose **Measure this tab**, then return to **Chrome activity** to see the last observation and how many requests reported a size. The hostname follows the focused tab as you browse. Page totals follow only the top document you selected. The same document can change its route and keep the meter. A reload, new document or 90 seconds away requires a fresh selection. Use **Stop measuring this tab** on the site to end page measurement or **Stop sharing** to end the session. Video and cross-origin requests can be missing.

The **Live traffic inspector** displays the selected Windows adapter, this computer's name, local IP addresses, MAC address, and measured received and sent bytes since monitoring started. **Connections** lists observed established TCP connections and their owning apps when Windows provides them. Select **Flag connections from this app** to get a review alert when a chosen app appears in a connection sample. This choice lasts for the monitoring session.

For **App usage**, **Packets** and **Peer usage**, select **Score host TCP/UDP flows** when starting the adapter. The official Windows installer must include Dumpcap and Npcap, and the current user must have capture access. The inspector shows host TCP/UDP frame headers, lengths and link-layer MAC addresses. **App usage** groups the last 30 seconds of captured traffic by Windows process name. Click a name to filter recent packets or choose **Unattributed** for traffic without a unique match. Each Chrome row includes activity from across the browser. Peer usage counts just the frames in the displayed window, up to 256 frames or 60 seconds. The adapter counters cover all observed adapter traffic. [Wireshark installation guide](https://www.wireshark.org/docs/wsug_html_chunked/ChBuildInstallWinInstall.html)

Under **Alert tools**, choose **Run alert simulation** for a fictional port-23 connection. The same service rule used on live samples produces the explanation. Simulation events stay in test history and never trigger phone delivery.

For phone delivery, choose **Create phone topic**, subscribe to that topic on `ntfy.sh` in the ntfy phone app, then choose **Enable phone alerts** and **Send test to phone**. Anyone who knows the topic can read or publish messages. Only a generic alert message leaves the computer. **Accepted by ntfy** confirms acceptance by the service. Check the notification on the phone for end-to-end confirmation. **Disconnect phone** forgets the local topic and disables future sends. [ntfy mobile instructions](https://docs.ntfy.sh/subscribe/phone/) · [ntfy publishing](https://docs.ntfy.sh/publish/)

### Base service

~~~bash
sentinelfusion serve
~~~

In a second Ubuntu terminal, use the same workspace virtual environment and state directory:

~~~bash
"$(bash scripts/setup-wsl.sh --print-env)/bin/sentinelfusion" pair
~~~

From the project directory, `bash scripts/run-local.sh serve` and `bash scripts/run-local.sh pair` are equivalent and use the installed WSL environment directly.

Open [the local dashboard](http://localhost:8000/) and enter the code. A code is single-use and expires after ten minutes. Use the same origin on subsequent visits. The app can run with its default settings and an installed frontend. Stop it with Ctrl+C. The API exposes [health](http://localhost:8000/api/v1/health) and [readiness](http://localhost:8000/api/v1/readiness).

Choose **Run archived replay** to score the local held-out flows after preparing the dataset and training XGBoost. The dashboard shows generated predictions and any resulting replay alerts. It keeps throughput and camera panels empty until the selected mode has those observations.

## Fresh-clone offline replay (Linux or WSL)

This procedure requires the audited dataset archive described in [the dataset card](dataset-card.md). The archive and trained model are not assumed to exist in a fresh checkout. Use a new state directory to avoid accidentally reusing previous artifacts.

~~~bash
git clone --branch V1 https://github.com/anuushka-dev/SentinelFusion.git
cd SentinelFusion
bash scripts/setup-wsl.sh
export UV_PROJECT_ENVIRONMENT="$(bash scripts/setup-wsl.sh --print-env)"
uv_bin="$(bash scripts/setup-wsl.sh --print-uv)"
export PATH="$UV_PROJECT_ENVIRONMENT/bin:$PATH"
export STATE_DIR="$(mktemp -d)"
"$uv_bin" sync --locked --group ml
npm --prefix frontend ci
npm --prefix frontend run build
sentinelfusion data prepare --archive /absolute/path/to/Cyber_Risk_Detection_System.zip
sentinelfusion data validate
sentinelfusion train network --config configs/training/network.toml
sentinelfusion evaluate --model-id xgboost
sentinelfusion serve
~~~

In another terminal, use the same virtual environment and exact STATE_DIR value, then run `sentinelfusion pair`. Open http://localhost:8000/ and enter the pairing code. Choose **Offline replay → Run archived replay**. Confirm that predictions appear and that the replay is distinguished from live capture. Record the commit SHA, dataset hash, evaluation output and replay result. Do not report a successful fresh-clone reproduction until these steps have actually passed. Keep the archive and private state out of Git.

## Enable approved features

Use process environment overrides or a private local `.env` based on [the sample settings](../.env.example). Capture, camera and outbound integrations default to disabled. WSL interface counters require an explicitly authorized interface. Flow classification also needs the packet-socket permission, an installed network model and compatible observed features.

~~~bash
NETWORK_SENSOR_ENABLED=true NETWORK_INTERFACE=lo NETWORK_MODEL_ID=xgboost sentinelfusion serve
~~~

The command above selects the WSL loopback counters for a local test and loads the trained model if already installed in your state directory. For network model reproduction, use the audited archive from [the dataset card](dataset-card.md):

~~~bash
sentinelfusion data prepare --archive /path/to/Cyber_Risk_Detection_System.zip
sentinelfusion data validate
sentinelfusion train network --config configs/training/network.toml
sentinelfusion evaluate --model-id xgboost
~~~

For vision, install the approved checkpoint with `sentinelfusion import-vision-weights /path/to/ssdlite320_mobilenet_v3_large_coco-a79551df.pth` before starting with `VISION_ENABLED=true VISION_DEVICE=cpu`. Use the browser's Start and Stop controls. The checkpoint source and expected hash are in [the vision model card](model-cards/vision.md). Runtime startup does not download weights.

With the CPU vision extra and approved checkpoint installed, this opt-in command starts the detector and measures **WSL loopback only**. Camera access still requires the browser's Start button and permission.

~~~bash
NETWORK_SENSOR_ENABLED=true NETWORK_INTERFACE=lo FLOW_CAPTURE_ENABLED=false \
  VISION_ENABLED=true VISION_DEVICE=cpu bash scripts/run-local.sh serve
~~~

| Setting | Purpose |
| --- | --- |
| `APP_ENV`, `LOG_LEVEL`, `APP_PROFILE` | Runtime environment, diagnostics and local/container binding profile. |
| `APP_HOST`, `APP_PORT`, `FRONTEND_DIR`, `STATE_DIR` | Listener, dashboard build, and private Linux state. Windows access uses loopback forwarding. |
| `NETWORK_SENSOR_ENABLED`, `NETWORK_INTERFACE`, `FLOW_CAPTURE_ENABLED`, `WINDOWS_INGEST_ENABLED` | Explicitly authorized sensor scopes. |
| `NETWORK_MODEL_ID`, `ALLOW_EXPERIMENTAL_NETWORK_MODEL` | Selected network model and opt-in for experimental artifacts. |
| `VISION_ENABLED`, `VISION_DEVICE`, `VISION_MODEL_ID`, `VISION_THRESHOLD` | Vision model, CPU/CUDA profile and score threshold. |
| `PERSON_COUNT_THRESHOLD`, `INTRUSION_CONFIDENCE_THRESHOLD`, `CORRELATION_WINDOW_SECONDS`, `SENSOR_FRESHNESS_SECONDS`, `ALERT_COOLDOWN_SECONDS` | Correlation and alert policy. |
| `EVENT_QUEUE_CAPACITY`, `EVENT_RETENTION_DAYS`, `MAX_EVENTS` | Queue, retention and database event limits. |
| `REMOTE_NOTIFICATIONS_ENABLED`, `TELEMETRY_EXPORT_ENABLED` | Reserved settings. Keep both disabled in this candidate. |

Use [deployment](deployment.md) for Docker. Use the [phase verification report](phase-reports/phases-03-13.md) before relying on any sensor or model for operational decisions.
