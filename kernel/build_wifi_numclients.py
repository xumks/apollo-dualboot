"""Kernel variant: the P5 mount-API backport plus a one-client WLFW handshake.

The Apollo device tree carries qcom,cnss-daemon-support, so cnss2 announces two
WLFW clients to the QCA6390 firmware.  cnss-daemon, that second client, only
exists on Android; here the firmware waits for it and never sends the
request-memory indication, which shows up as "Timeout waiting for FW ready
indication" 41 s after the host capability exchange.  A working QCA6390
reference system reports one client and receives the request immediately.

Everything else is the proven kernel-p5-mountapi variant, which systemd needs
in order to start at all.
"""
from pathlib import Path
import build_p5_mountapi as base
from prepare_kernel import sha

QMI = 'drivers/net/wireless/cnss2/qmi.c'
OLD = """	req->num_clients_valid = 1;
	if (test_bit(ENABLE_DAEMON_SUPPORT,
		     &plat_priv->ctrl_params.quirks))
		req->num_clients = 2;
	else
		req->num_clients = 1;
"""
NEW = """	req->num_clients_valid = 1;
	/* Only this kernel registers with WLFW on Apollo. Announcing a second
	 * client makes the firmware wait for the missing cnss-daemon before it
	 * sends the request-memory indication. */
	req->num_clients = 1;
"""


def edit_qmi(text):
    if text.count(OLD) != 1:
        raise ValueError('Host capability client count snippet not found once')
    return text.replace(OLD, NEW)


base.DEST = base.pp.ROOT / 'artifacts' / 'kernel-wifi-numclients'
base.PATCH = base.pp.ROOT / 'kernel' / 'wifi-numclients.patch'
base.EXTRA_EXPECT = {
    QMI: 'fbedfb6b8ef5c049148433d015775f7753b3d1d51d37ba780975f27ac7456ce6'}
base.EXTRA_EDITS = {QMI: edit_qmi}

if __name__ == '__main__':
    base.build()
    record = base.DEST / 'kernel-build.json'
    info = __import__('json').loads(record.read_text())
    info.update(variant='wifi-numclients')
    record.write_text(__import__('json').dumps(info, indent=2))
    print('variant saved to', base.DEST, 'patch', sha(base.PATCH))
