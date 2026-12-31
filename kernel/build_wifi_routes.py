"""Kernel variant: the Wi-Fi WLFW handshake plus zero-gateway IPv4 routes.

NetworkManager 1.58 (the version this rootfs ships) puts RTA_GATEWAY=0.0.0.0 on
every IPv4 route it installs.  This 4.19 tree copies the 5.x parser, which sets
fc_gw_family = AF_INET whenever the attribute is present, so the FIB then tries
to resolve 0.0.0.0 as a next hop and rejects the request with

    Network is unreachable (-101) "Nexthop has invalid gateway"

Measured on the device: no IPv4 route could be installed at all, not even the
on-link prefix route of a dummy interface, which left wlan0 associated with a
DHCP lease but with no routes.  An all-zero gateway cannot be a next hop, so a
zero RTA_GATEWAY now means "no gateway" and the route stays on-link.

The rest is the proven kernel-wifi-numclients variant (P5 mount API backport plus
one WLFW client), which the phone already boots.
"""
import json
import build_wifi_numclients as wifi
import prepare_persistent as pp
from prepare_kernel import sha

FRONTEND = 'net/ipv4/fib_frontend.c'
OLD = """		case RTA_GATEWAY:
			has_gw = true;
			cfg->fc_gw_family = AF_INET;
			cfg->fc_gw4 = nla_get_be32(attr);
			break;
"""
NEW = """		case RTA_GATEWAY:
			cfg->fc_gw4 = nla_get_be32(attr);
			/* NetworkManager 1.58 sends RTA_GATEWAY=0.0.0.0 for
			 * on-link routes.  Treating that attribute as a gateway
			 * makes the FIB resolve 0.0.0.0 as a next hop and fail
			 * with ENETUNREACH, so no IPv4 route is installed for
			 * any interface.  A zero address is not a next hop: the
			 * route stays on-link, which is what was meant.
			 */
			if (cfg->fc_gw4) {
				has_gw = true;
				cfg->fc_gw_family = AF_INET;
			}
			break;
"""


def edit_frontend(text):
    if text.count(OLD) != 1:
        raise ValueError('RTA_GATEWAY snippet not found once')
    return text.replace(OLD, NEW)


wifi.base.DEST = pp.ROOT / 'artifacts' / 'kernel-wifi-routes'
wifi.base.PATCH = pp.ROOT / 'kernel' / 'wifi-routes.patch'
wifi.base.EXTRA_EXPECT = dict(
    wifi.base.EXTRA_EXPECT,
    **{FRONTEND: '7fb99ca52f5b0ceff2c48acf60b3094015d65598fe7658f0dd80d8ac6b0be3fa'})
wifi.base.EXTRA_EDITS = dict(wifi.base.EXTRA_EDITS, **{FRONTEND: edit_frontend})

if __name__ == '__main__':
    wifi.base.build()
    record = wifi.base.DEST / 'kernel-build.json'
    info = json.loads(record.read_text())
    info.update(variant='wifi-routes')
    record.write_text(json.dumps(info, indent=2))
    print('variant saved to', wifi.base.DEST, 'patch', sha(wifi.base.PATCH))
