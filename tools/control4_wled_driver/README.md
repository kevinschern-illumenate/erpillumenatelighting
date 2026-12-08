# Control4 driver for ilLumenate RGB+CCT tape on WLED controllers

A Control4 DriverWorks driver that shows a WLED 5-in-1 PWM controller, such as the Gledopto GL-C-211WL,
as one native Control4 light. It supports on/off, dimming with ramps, full color, and tunable white
across the tape's own warm-to-cool range. WLED presets and effects are available in programming.
Control is local over HTTP. No cloud account or bridge is needed.

**Status:** v0.1.0. It passes 22 automated tests against a mock WLED controller but has not yet run on
a Control4 system or a real GL-C-211WL. The "First run on Control4" checklist below covers what only
real hardware can confirm.

The built driver is [`dist/illumenate_wled_light.c4z`](dist/illumenate_wled_light.c4z).

## Demo setup with the GL-C-211WL

### 1. Wire the tape

1. With the power off, wire the 24 V supply to the controller's DC input. Check the controller's label
   for its input voltage range first.
2. Wire the tape to the five outputs: V+ (common), R, G, B and the two whites. Note which white output
   the label calls warm (WW) and which cool (CW).
3. Keep each channel under the controller's per-channel current rating. Tape watts per meter × meters
   ÷ 24 V gives the total amps.

### 2. Join the controller to the network

1. Power on. On a phone or laptop, join the controller's Wi-Fi hotspot. Stock WLED calls it `WLED-AP`
   with password `wled1234`; Gledopto's manual may list a different name.
2. Open `http://4.3.2.1` if the setup page doesn't open by itself.
3. Under **WiFi Setup**, enter the demo network's name and password. The ESP32 only joins 2.4 GHz
   networks. Save, and the controller restarts on that network.
4. Find its IP address in the router's client list and **reserve it** (a DHCP reservation), so the
   address never changes.

### 3. Check the LED settings

In the controller's web page, open **Config → LED Preferences**:

- The output type must be the 5-channel **PWM RGB+CCT** type, with five pins filled in. Leave the pins
  as Gledopto shipped them.
- Set automatic white calculation from RGB to **None**, and leave "Calculate CCT from RGB" unchecked.
  The driver controls the white channels itself.
- Save.

### 4. Bench-test the tape before Control4

These are the same requests the driver sends. Replace `192.168.1.50` with the controller's IP.

On Windows (PowerShell):

```powershell
Invoke-RestMethod http://192.168.1.50/json/info
Invoke-RestMethod -Method Post -Uri http://192.168.1.50/json/state -ContentType 'application/json' -Body '{"on":true,"bri":128,"seg":[{"id":0,"fx":0,"col":[[0,0,0,255]],"cct":0}]}'
```

On Mac or Linux:

```bash
curl http://192.168.1.50/json/info
curl -X POST http://192.168.1.50/json/state -H 'Content-Type: application/json' -d '{"on":true,"bri":128,"seg":[{"id":0,"fx":0,"col":[[0,0,0,255]],"cct":0}]}'
```

| Body to send | The tape should show |
| --- | --- |
| `{"on":true,"bri":128,"seg":[{"id":0,"fx":0,"col":[[0,0,0,255]],"cct":0}]}` | Warm white at half brightness |
| `{"seg":[{"id":0,"col":[[0,0,0,255]],"cct":255}]}` | Cool white |
| `{"seg":[{"id":0,"col":[[255,0,0,0]]}]}` | Red only, no white |
| `{"seg":[{"id":0,"col":[[0,255,0,0]]}]}` | Green only |
| `{"seg":[{"id":0,"col":[[0,0,255,0]]}]}` | Blue only |
| `{"on":false}` | Off |

In `/json/info`, `leds.lc` should be `7`, meaning the output reports RGB, white and CCT. If warm and cool
are swapped, swap the WW and CW wires. If a color shows on the wrong channel, recheck the wiring
against the label before changing any pins.

### 5. Save presets in WLED

Save these on the controller's main page (Presets → Create preset):

| ID | Name | Setting |
| --- | --- | --- |
| 1 | Warm Evening | Warm white at 40% |
| 2 | Bright Task | Mid white at 100% |
| 3 | Movie | Deep blue at 10% |
| 4 | Party | Colorloop effect |
| 5 | Night Light | Warmest white at 5% |

Under **Config → LED Preferences → Apply preset at boot**, choose preset 1. The tape then comes back
on warm after a power cut.

### 6. Load the driver in Control4

1. Download [`dist/illumenate_wled_light.c4z`](dist/illumenate_wled_light.c4z) and copy it to
   `Documents\Control4\Drivers` on the PC running Composer Pro.
2. In Composer Pro, open **System Design → Items → Search**, choose **Local**, search for
   `ilLumenate`, and add the driver to the room.
3. In the driver's **Properties**:
   - Set **Device IP** to the controller's address.
   - Set **Tape Warm White (K)** and **Tape Cool White (K)** to the tape's white chips (defaults 2700 and
     6500).
4. Refresh Navigators.

### First run on Control4: what to check

Turn **Debug Mode** to On for the first run. Every command and reply then shows in Composer's Lua output.

- [ ] **Current Status** reads Online, and **Firmware Version** and **Presets** are filled in.
- [ ] The Navigator brightness slider dims the tape, and the level shown matches.
- [ ] The color picker sets colors, and the color temperature slider runs from warm to cool.
- [ ] A change made in the WLED app shows in Navigator within about 5 seconds.
- [ ] A keypad button programmed to Toggle switches the tape.
- [ ] **Run Preset** lists the WLED presets in programming. Use **Refresh Presets and Effects** after
      saving new ones.
- [ ] A lighting scene that includes the tape sets its level and color.
- [ ] Unplugging the controller shows Offline within two polls, and it recovers when plugged back in.

If something fails, copy the Lua output and share it so the driver can be fixed.

## How it maps Control4 to WLED

| Control4 command | WLED request (`POST /json/state`) |
| --- | --- |
| On / Off / Toggle | `{"on":true}` / `{"on":false}` |
| Brightness, with ramp | `{"on":true,"bri":0-255,"tt":ramp in 100 ms steps}` |
| Color temperature | `{"seg":[{"id":0,"fx":0,"col":[[0,0,0,255]],"cct":0-255}]}`. The tape's Kelvin range is mapped linearly onto 0 (warm) to 255 (cool). |
| Full color (CIE x,y) | `{"seg":[{"id":0,"fx":0,"col":[[r,g,b,0]]}]}`. The xy is converted to sRGB; WLED's gamma setting does the rest. |
| Run Preset / Run Effect | `{"ps":id}` / `{"on":true,"seg":[{"id":0,"fx":id}]}` |

State is read back with `GET /json/state` every poll interval (default 5 s) and from each command's
reply. Commands that arrive while a request is out, such as from a dragged slider, are merged into one request.

## Not in v0.1.0

- **No auto-discovery (SDDP).** Type the controller's IP in Composer.
- **No keypad button-link connections.** Program keypad buttons with the light's commands instead.
- **No ramp progress.** Navigator jumps to the target level instead of animating the ramp. The tape still
  fades.
- **No stopping a ramp halfway.**
- **One WLED segment per controller.** That's the normal setup for a single tape run.

## Development

Needs Lua 5.1 (the Control4 Director's version), Python 3 and curl.

```bash
tools/control4_wled_driver/tests/run_tests.sh   # 22 tests: color math, then the driver against a mock WLED
tools/control4_wled_driver/build.sh             # checks Lua and XML, writes dist/illumenate_wled_light.c4z
```

| Path | What it is |
| --- | --- |
| `driver/driver.xml` | Manifest: light_v2 proxy on binding 5001, capabilities, properties, actions, programming commands |
| `driver/driver.lua` | Everything else: color math, HTTP to WLED, polling, proxy commands |
| `driver/www/documentation.html` | The documentation Composer shows for the driver |
| `tests/mock_wled.py` | A stand-in WLED controller (state, info, presets, effects) |
| `tests/c4_stub.lua` | A stand-in for the Control4 runtime calls the driver makes |
| `tests/test_driver.lua` | The tests |

Bump `DRIVER_VERSION` in `driver.lua` and `<version>` in `driver.xml` together for each release, then rebuild.

## References

- Control4 light_v2 message and parameter names were checked against
  [finitelabs/control4-esphome](https://github.com/finitelabs/control4-esphome), an actively maintained light
  driver. Only the interface names were used; none of its AGPL-licensed code is in this driver.
- [WLED JSON API](https://kno.wled.ge/interfaces/json-api/).
- [MMeffert/Control4-WLED-Driver](https://github.com/MMeffert/Control4-WLED-Driver) (MIT, tunable white only)
  was reviewed for prior art.
