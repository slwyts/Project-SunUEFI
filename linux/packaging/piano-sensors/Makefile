# The RPM and pacman packages use the same paths and device matching.
SRCDIR ?= .
upstream := $(SRCDIR)/piano-sensors
units := $(DESTDIR)/usr/lib/systemd/system

.PHONY: install
install:
	test -n "$(DESTDIR)"
	install -Dm755 -t "$(DESTDIR)/usr/lib/piano-sensors" \
		"$(upstream)/piano-sensors-import" "$(upstream)/piano-sensors-lp-table" "$(upstream)/piano-sensors-wait"
	install -Dm644 "$(upstream)/debian/piano-sensors.piano-sensors-import.service" "$(units)/piano-sensors-import.service"
	install -Dm644 "$(upstream)/debian/piano-sensors.adsprpcd-sensorspd.service" "$(units)/adsprpcd-sensorspd.service"
	# FastRPC udev starts the generic services. Piano uses only the sensors PD.
	install -Dm644 60-piano.conf "$(units)/adsprpcd.service.d/60-piano.conf"
	install -Dm644 60-piano.conf "$(units)/adsprpcd_audiopd.service.d/60-piano.conf"
	install -Dm644 "$(upstream)/iio-sensor-proxy-piano.conf" "$(units)/iio-sensor-proxy.service.d/piano.conf"
	install -Dm644 "$(upstream)/debian/piano-sensors.udev" "$(DESTDIR)/usr/lib/udev/rules.d/81-piano-sensors.rules"
	install -Dm644 "$(SRCDIR)/LICENSE" "$(DESTDIR)/usr/share/licenses/piano-sensors/LICENSE"
	install -Dm644 "$(SRCDIR)/SOURCE" "$(DESTDIR)/usr/share/doc/piano-sensors/source.json"
