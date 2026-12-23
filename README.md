# Hantek 1008C for macOS

An unofficial eight-channel USB oscilloscope interface with voltage and CC-65 current modes, Autoset, cursors, capture history and CSV/PNG export.

![Hantek 1008C interface showing simulated voltage and current](review/round3.png)

The screenshot uses simulated signals. The default offsets were measured on one unit. Check zero and scale against a known reference on your own instrument.

## Getting started

Install Python 3 with pip, connect the scope, and clone the repository or extract the downloaded ZIP. Open the project folder. Double-click **Hantek.command** in Finder. Keep Terminal open and use one browser tab at http://127.0.0.1:18008. Control-C in Terminal quits. If needed, run `zsh Hantek.command` from this folder. First setup uses Python 3 and pip. The server listens only on loopback. Starting acquisition disables the device generator.

## Measuring current

1. Select any CH tile and choose CC-65. Match the physical switch. 1 mV/10 mA means 100 mV/A. 1 mV/100 mA means 10 mV/A. Choosing the wrong setting produces a tenfold error. See the [manufacturer’s manual](https://hantek.com/uploadpic/hantek/files/20231113/CC-65%20Manual.pdf).
2. Use the probe's zero control with empty closed jaws. Wait for fresh live data, then click Zero. This subtracts the displayed burst's full mean from that channel, including any DC signal. Reset zero cancels it. Recheck zero after changing range, moving the clamp or reconnecting. Browser storage remembers channel settings including zero.
3. Clamp one conductor and use Invert to reverse sign. Fit centers and scales the display. Input range changes hardware gain. Units/div changes only the display. Range labels are approximate ADC spans, never electrical safety ratings.
4. Verify against a known reference before relying on measurements. The starting offsets in scope.py came from this scope with unknown input conditions. Neither gain nor timing has been independently calibrated. Check for clipping and probe overload separately.

## Capture behavior

All eight inputs are acquired together. Checkboxes control visibility. The graph and measurements use the middle 251 samples or a window around a software edge. Free display is used when no edge matches. Single grabs the next burst, without waiting for a trigger. Two clicks measure on the selected channel. Frequency uses rising crossings and can be misleading with noise or aliasing. The nominal time axis assumes 25 samples per division per the upstream driver. Fast events between bursts are missed.

Pause to inspect up to 100 recent bursts. Probe, range or timebase changes clear history. CSV includes all 500 points on all inputs, before and after probe conversion. PNG saves the plot. After idle the device is released and reopening takes several seconds. Live mode retries failures. If USB remains offline, close competing scope software and reconnect the scope.

## Driver

Adapted [mfg92/hantek1008py](https://github.com/mfg92/hantek1008py/tree/302e45ad9d47dafec8a57c36aaca0b76647b221d) under Apache 2.0 (driver/LICENSE). Local edits select bundled libusb, reuse the active configuration, validate unit-specific replies by length, remove optional override decorators, expose range/time changes and release without a bus reset.

## Autoset

Select a channel, match the probe setting and click **Autoset**. It takes fresh measurements even while paused and returns to the previous run state. It chooses the input range, units per division and position for that input. A stable repeating signal selects a rising trigger and an estimated timebase for about three cycles, verified with a second capture. Otherwise the existing timebase stays in place with free triggering. Timebase and trigger are shared across channels. Frequency uses the full burst.

Autoset keeps the probe selection, inversion and software zero. Recheck zero after hardware range changes because offsets can vary. Autoset runs once. Repeat it if the signal changes or clips.

## Capture speed

Live mode displays the delivered burst rate, averaged over roughly half a second. This differs from the ADC sample rate. It depends on timebase, USB controller, Mac and browser load. Keep just one scope tab active for best performance. Refresh an already-open tab after upgrading the server.

The USB worker overlaps one upcoming burst with display work. Pause freezes the selected frame and allows an outstanding USB operation to finish. The server keeps the scope awake for about 10 seconds to make short pauses fast. Single and Autoset request fresh captures. Hidden traces are still present in history and exports.

Optimized timing retains command replies, acquisition-ready polling, packet length checks and ADC range validation. On a failed fast transfer the server retries with conservative timing for the rest of the session. To start in this mode manually, stop the server and run `.venv/bin/python scope.py --safe-usb`. Restart normally to re-enable fast timing.

Run `.venv/bin/python -m unittest` for the offline checks. The browser requests little-endian binary packets with ten 64-bit floating-point header fields (burst completion time, eight channel offsets and fast-mode flag), followed by 500 interleaved rows of eight unsigned 16-bit ADC values. Existing JSON clients can continue to POST the timebase and gains without the binary flag.
