# Satellite and aerial backgrounds

Open a project map or a stakeout target and switch **Satellite background** on.
The background starts off. Before enabling it, the page explains that the image
provider receives the viewed area and the phone needs an Internet connection.
The device never downloads or proxies these images. A device hotspot without
Internet can still display and operate the survey map, target list and guidance.

The default source is **EOX Sentinel-2 cloudless 2016, approximately 10 m**. It is
an old satellite mosaic for orientation. It cannot establish a boundary, replace
a survey reference or explain centimetre-scale RTK differences. Its source is
[EOxCloudless](https://cloudless.eox.at), provided by
[EOX IT Services GmbH](https://eox.at), under
[Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/).
The displayed credits retain the modified Copernicus Sentinel data 2016 notice.
The provider explicitly permits embedding this edition in commercial apps;
its [current FAQ](https://cloudless.eox.at/documentation/faq) describes fair use,
rate limiting and the absence of an uptime guarantee. Later imagery editions
have different permissions. See the provider's
[licence information](https://cloudless.eox.at/documentation/license).

Use **Configure imagery source** to enter another public, open imagery service.
The supported format is **WMS 1.1.1, EPSG:4326, JPEG output**. Enter the service
URL, one published image layer name, a source name/date, attribution, source
website and licence link. Use the provider's documentation to supply the correct
credits. Service URLs must use HTTPS and contain no credentials, API keys or
tokens. **Save source** leaves the background off; enable it explicitly when
ready. The service must permit anonymous cross-origin image requests (CORS).
No provider key is included in the application.

The [documented EOX service](https://cloudless.eox.at/documentation/usage) is
`https://tiles.maps.eox.at/map`, with image layer `s2cloudless`. Its
[official capabilities](https://tiles.maps.eox.at/map?SERVICE=WMS&REQUEST=GetCapabilities&VERSION=1.1.1)
identify this as the 2016 latitude/longitude layer. Using the same projection as
the survey map keeps image positions aligned during pan, zoom and following.
The map credits remain part of the interface while the background is enabled.
Retain them when publishing a screenshot containing the images.

Source settings and opt-in stay in this browser, separately for each identified
receiver, with a limit of eight receivers. They are absent from device backups
and survey exports. The application stores no image pack or offline cache;
normal browser HTTP caching follows the provider's response headers. A changed
receiver is identified again before its saved preference can load images.

If an image fails, the map remains interactive and shows **Retry background**.
There is no automatic error retry loop. After restoring the phone's Internet,
retry or turn the background off. Visible requests are bounded to two images,
at most 1024 pixels per side; rapid view changes cancel obsolete image loads.
