# Spider-Man Web Shooter — GitHub Pages + MoonIoT

This edition removes Flask and the laptop-side Python server. GitHub Pages hosts the static animation page. The ESP8266 detects the wrist flick and publishes `SHOOT` to a MoonIoT Text component. The browser connects to MoonIoT as an `app` client and listens to that component's `/value` MQTT topic.

## Project files

- `index.html` — static website, brick-wall animation, manual test/clear buttons, MoonIoT connection panel.
- `esp8266/main.py` — short student-facing ESP8266 program.
- `esp8266/mpu6050.py` — MPU6050 driver and flick detector.
- `esp8266/moon.py` — copy of the MoonIoT library supplied for this project. If the board firmware already provides the matching `moon` module, the built-in module can be used instead.

## 1. Set up the MoonIoT card

1. Add a **Text** component to the MoonIoT device used by the ESP8266.
2. Find the component ID for that Text card.
3. Keep the user token, device token, and component ID ready. The sample ID in the code and webpage is `1234`; replace it with the real ID.

## 2. Set up the ESP8266

1. Wire the MPU6050: SDA → D2/GPIO4, SCL → D1/GPIO5, VCC → 3V3, GND → GND.
2. Save the Wi-Fi credentials on the board using the MoonTinker Wi-Fi setup. `moon.connect()` reads the saved `wifi_config.py`; do not put the Wi-Fi password in `main.py`.
3. Upload `mpu6050.py` and, if needed, `moon.py` to the ESP8266 filesystem.
4. Open `esp8266/main.py` and replace `USER_TOKEN`, `DEVICE_TOKEN`, and `COMPONENT_ID`.
5. Run `main.py`. Keep the sensor still during calibration, then make a quick downward wrist flick.

The board sends the text `SHOOT` using `moon.send(COMPONENT_ID, "SHOOT")`. `moon.send()` publishes to `<topic_root>/c/<component_id>/value` when its MQTT fast lane is active, and falls back to the HTTP update endpoint otherwise.

## 3. Publish the website with GitHub Pages

1. Create a GitHub repository.
2. Put `index.html` in the repository root (not inside a subfolder).
3. Push/commit the file.
4. In **Settings → Pages**, choose **Deploy from a branch**, select the default branch and `/ (root)`, then save.
5. Open the published GitHub Pages URL over HTTPS.

No Python installation, Flask server, laptop IP, or local server is required for the static website.

## 4. Connect the browser to MoonIoT

1. Open the GitHub Pages site.
2. Select **MOONIOT SETUP**.
3. Enter the same user token and device token used in `main.py`.
4. Enter the same Text component ID.
5. Select **CONNECT TO MOONIOT**. The page requests credentials with `client_kind=app`, connects to the returned broker URL over WebSockets, and subscribes to `<topic_root>/c/<component_id>/value`.
6. Keep the page open. Use the wrist flick or the on-screen **SHOOT WEB** test button.

The page ignores retained MQTT messages when it first subscribes, so an old `SHOOT` value should not trigger a new animation just because the page was opened again.

## Important security note

- Never commit real user/device tokens to GitHub, even in a private-looking code sample. The browser setup form keeps the values in page memory only; it does not write them into the repository or local storage.
- These tokens are still visible to the person using browser developer tools and to scripts running in that page. Use this direct-browser approach only in a trusted, controlled environment. For a public classroom site or untrusted users, put the MoonIoT credential request behind a small authenticated serverless proxy and keep long-lived tokens out of the browser.
- The `moon.py` manual documents `client_kind=app` for the phone/web control surface, the broker URL, and the component topic structure. However, the manual does not specify the browser API's CORS policy or the exact WebSocket endpoint behavior for a third-party GitHub Pages origin. The included page therefore attempts the documented flow, but it must be tested against the live MoonIoT service. If the credential request fails with a browser CORS error, GitHub Pages alone cannot fix that; use a secure proxy or ask the MoonIoT service to allow the GitHub Pages origin.
- The browser MQTT connection requires the returned broker endpoint to accept WebSocket connections. If it does not, the service must provide the correct WebSocket URL/port/path or a proxy.

## Troubleshooting

- **Browser says it cannot reach the MoonIoT API:** check the browser console. A CORS/preflight failure needs server-side CORS support or a proxy; it is not fixed by changing the ESP8266 code.
- **MQTT connects but no web animation appears:** verify the Text component ID, confirm the ESP8266 prints `MoonIoT event sent: True`, and check that the page is listening to the matching component.
- **Manual SHOOT WEB works but the sensor does not:** check MPU6050 wiring, keep the sensor still during calibration, and adjust the `threshold=0.65` value if needed.
- **MQTT is disabled:** the manual says `GetMqttCredentials` can return `enabled: false`; in that case the browser cannot subscribe until MQTT is enabled for the MoonIoT service.

## Source reference

The implementation follows the supplied MoonIoT `moon.py` manual, particularly:

- `GetMqttCredentials` accepts `client_kind=app` for the phone/web control surface.
- The MQTT message topics are `<topic_root>/c/<component_id>/state` for app-to-board commands and `<topic_root>/c/<component_id>/value` for board-to-app values.
- `moon.send()` sends a retained `/value` message on MQTT and falls back to `UpdateComponentStatus` on HTTP.

Manual: <https://moontinker.com/help/iot/MoonIoT-moon-py-Manual.html>
