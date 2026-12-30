/* Host-only tests for the pure decision functions of the persistent PID 1.
 * Compiles initramfs/persistent.c with APOLLO_HOST_TEST so every device path
 * (mount, mknod, reboot, exec) is excluded. No target code is executed.
 */
#define APOLLO_HOST_TEST 1
#include "persistent.c"

static unsigned failures, total;

static void check(const char *name, int condition) {
    ++total;
    if (!condition) {
        printf("FAIL %s\n", name);
        ++failures;
    }
}

static void build_gpt(uint8_t *header, uint8_t *entry) {
    memset(header, 0, 512);
    memcpy(header, "EFI PART", 8);
    header[8] = 0x00; header[9] = 0x00; header[10] = 0x01; header[11] = 0x00;
    header[12] = 92;
    header[72] = 2;
    header[80] = 128;
    header[84] = 128;
    memset(entry, 0, MAX_ENTRY_SIZE);
    static const uint8_t type[16] = {0xaf, 0x3d, 0xc6, 0x0f, 0x83, 0x84, 0x72, 0x47,
                                     0x8e, 0x79, 0x3d, 0x69, 0xd8, 0x47, 0x7d, 0xe4};
    static const uint8_t unique[16] = {0xaf, 0x3d, 0xc6, 0x0f, 0x83, 0x84, 0x72, 0x47,
                                       0x8e, 0x79, 0x3d, 0x69, 0xd8, 0x47, 0x7d, 0xe4};
    memcpy(entry, type, 16);
    memcpy(entry + 16, unique, 16);
}

static void build_ext4(uint8_t *block, uint16_t state, uint32_t incompat) {
    memset(block, 0, 2048);
    uint8_t *super = block + 1024;
    super[0x38] = 0x53;
    super[0x39] = 0xEF;
    super[0x3A] = (uint8_t)(state & 0xff);
    super[0x3B] = (uint8_t)(state >> 8);
    super[0x60] = (uint8_t)(incompat & 0xff);
    super[0x61] = (uint8_t)((incompat >> 8) & 0xff);
    super[0x62] = (uint8_t)((incompat >> 16) & 0xff);
    super[0x63] = (uint8_t)((incompat >> 24) & 0xff);
    for (unsigned index = 0; index < 16; ++index) super[0x68 + index] = (uint8_t)(0x11 + index);
}

int main(void) {
    uint8_t header[512], entry[MAX_ENTRY_SIZE], block[2048];
    char text[37];

    static const uint8_t linux_guid[16] = {0xaf, 0x3d, 0xc6, 0x0f, 0x83, 0x84, 0x72, 0x47,
                                           0x8e, 0x79, 0x3d, 0x69, 0xd8, 0x47, 0x7d, 0xe4};
    guid_text(linux_guid, text);
    check("guid mixed-endian", !strcmp(text, "0fc63daf-8483-4772-8e79-3d69d8477de4"));

    uuid_text(linux_guid, text);
    check("ext4 uuid plain order", !strcmp(text, "af3dc60f-8384-7247-8e79-3d69d8477de4"));

    build_gpt(header, entry);
    uint64_t entries_lba = 0;
    uint32_t count = 0, stride = 0;
    check("gpt geometry", gpt_geometry(header, sizeof header, &entries_lba, &count, &stride) == 0);
    check("gpt entries lba", entries_lba == 2);
    check("gpt count", count == 128);
    check("gpt stride", stride == 128);
    check("gpt partuuid", gpt_partuuid(entry, 128, text) == 0 &&
          !strcmp(text, "0fc63daf-8483-4772-8e79-3d69d8477de4"));

    header[0] = 'X';
    check("gpt rejects bad signature",
          gpt_geometry(header, sizeof header, &entries_lba, &count, &stride) == -1);
    build_gpt(header, entry);
    header[80] = 0;
    check("gpt rejects zero count",
          gpt_geometry(header, sizeof header, &entries_lba, &count, &stride) == -1);
    build_gpt(header, entry);
    header[84] = 127;
    check("gpt rejects short stride",
          gpt_geometry(header, sizeof header, &entries_lba, &count, &stride) == -1);
    build_gpt(header, entry);
    header[92] = 0;
    check("gpt rejects oversize header", gpt_geometry(header, 91, &entries_lba, &count, &stride) == -1);
    memset(entry + 16, 0, 16);
    check("gpt rejects empty unique guid", gpt_partuuid(entry, 128, text) == -1);
    memset(entry, 0, 16);
    check("gpt rejects empty type guid", gpt_partuuid(entry, 128, text) == -1);

    char uuid[37];
    int clean = 0;
    build_ext4(block, 1, 0);
    check("ext4 clean volume", ext4_probe(block, sizeof block, uuid, &clean) == 0 && clean == 1);
    check("ext4 uuid", !strcmp(uuid, "11121314-1516-1718-191a-1b1c1d1e1f20"));
    build_ext4(block, 0, 0);
    check("ext4 unclean volume", ext4_probe(block, sizeof block, uuid, &clean) == 0 && clean == 0);
    build_ext4(block, 3, 0);
    check("ext4 error state is unclean", ext4_probe(block, sizeof block, uuid, &clean) == 0 && clean == 0);
    build_ext4(block, 1, 0x0004);
    check("ext4 journal recovery is unclean", ext4_probe(block, sizeof block, uuid, &clean) == 0 && clean == 0);
    build_ext4(block, 1, 0);
    block[1024 + 0x38] = 0;
    check("ext4 rejects bad magic", ext4_probe(block, sizeof block, uuid, &clean) == -1);
    build_ext4(block, 1, 0);
    check("ext4 rejects short read", ext4_probe(block, 1024, uuid, &clean) == -1);

    char value[16];
    memset(value, 0, sizeof value);
    check("cmdline finds token",
          token_value("androidboot.x=1 apollo.mode=rescue panic=0", "apollo.mode", value, sizeof value) == 1 &&
          !strcmp(value, "rescue"));
    memset(value, 0, sizeof value);
    check("cmdline finds first token",
          token_value("apollo.mode=root", "apollo.mode", value, sizeof value) == 1 && !strcmp(value, "root"));
    check("cmdline absent token",
          token_value("console=tty0", "apollo.mode", value, sizeof value) == 0);
    check("cmdline rejects oversized value",
          token_value("apollo.mode=0123456789abcdefgh", "apollo.mode", value, sizeof value) == -1);

    printf("{\"checks\":%u,\"failures\":%u,\"host_only\":true,\"device_paths_excluded\":true}\n",
           total, failures);
    return failures ? 1 : 0;
}
