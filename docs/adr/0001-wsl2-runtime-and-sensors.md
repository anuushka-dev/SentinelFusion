# ADR 0001 · Ubuntu WSL2 runtime and host sensor boundaries

**Status** Proposed

The target is a Windows laptop with Ubuntu 26.04.1 LTS running under WSL2, NAT networking, and a 4 GB RTX 3050 visible in the guest. The prototype mixes FastAPI service startup, camera access and packet capture assumptions. The application needs a single reproducible Linux environment and honest evidence of Windows host coverage.

## Decision and alternatives

| Option | Advantages | Constraints and disposition |
| --- | --- | --- |
| Ubuntu WSL2 application + Windows browser and sensor | Native camera permission, Linux tooling aligned with CI, CUDA visibility and independent Windows capture scope. | Requires testing localhost forwarding and scoped authentication. **Selected.** |
| Native Windows application | Direct access to interfaces and devices. | Duplicates the Linux dependency and GPU matrix. Keep Windows-native code focused on the sensor boundary. |
| Container-first whole system | Consistent deployment for supported workers. | Container networking and devices complicate coverage and consent. Add CPU and GPU container profiles after the WSL baseline. |
| Split service per component | Stronger isolation if measured bottlenecks justify it. | More lifecycle, protocol and offline complexity. Use one FastAPI application and isolate blocking inference in workers while keeping domain modules pure. |

Use the existing Ubuntu distro and NAT mode initially. Validate exact local binding, Windows-to-WSL forwarding and non-loopback denial before enabling any sensor or camera. Preserve Windows network, firewall and driver configuration during setup. Store the working Linux checkout and runtime state on WSL’s Linux filesystem once the implementation checkout is approved. [Microsoft WSL networking](https://learn.microsoft.com/windows/wsl/networking) · [Microsoft WSL file placement](https://learn.microsoft.com/en-us/windows/wsl/filesystems)

Start Windows telemetry with interface counters from the Windows IP Helper API. Evaluate an authorized Windows metadata source separately for useful bidirectional flow features. Compare native flow metadata and any capture-driver option for observed features, privileges, loss, licensing and interface visibility. Advertise counters-only operation until the required flow contract is supported. A WSL sensor may report guest observations under its own ID. Guests and containers report their actual visibility. Npcap remains optional and has separate distribution terms. [Windows GetIfTable2](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-getiftable2) · [Npcap OEM and redistribution](https://npcap.com/oem/)

Phase 02 acceptance requires a benign loopback reachability test and restricted listener. Phase 06 requires measured per-interface scope, repeatable metadata fixtures, observed counter changes and explicit missing-feature decisions. Leave the active prototype demo traffic generator out of the migration.
