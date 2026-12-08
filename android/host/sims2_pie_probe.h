/* QA-only readout, included after the touch helpers. Called under the machine
 * lock by script.c, never from an input/present hot path. No guest calls. */
void s2_pie_inspect(void)
{
    uint32_t manager = win_manager, root = 0;
    int cs = 0;
#ifdef VOID_HAS_CASTAWAY
    cs = s2_is_castaway();
    if (cs) { manager = cs_touch.manager; root = cs_touch.root; }
#endif
    if (!cs && manager && void_vm_readable(manager, 0x48)) root = MEM32(manager + 0x44);
    uint32_t pie = root ? touch_open_pie(manager, root) : 0;
    void_log("[pie-inspect] menu=%08X cs=%d", pie, cs);
    if (!pie || !void_vm_readable(pie, cs ? 0x208 : 0x258)) return;
    uint32_t sentinel = MEM32(pie + (cs ? 0x204 : 0x254));
    uint32_t node = sentinel && void_vm_readable(sentinel, 4) ? MEM32(sentinel) : 0;
    unsigned count = 0;
    for (; node && node != sentinel && count < 64 && void_vm_readable(node, cs ? 0x48 : 0x6C);
         ++count, node = MEM32(node)) {
        uint32_t id = MEM32(node + (cs ? 0x44 : 0x68)), label = 0;
        uint32_t list = MEM32(pie + 0x54);
        uint32_t head = list && void_vm_readable(list, 4) ? MEM32(list) : 0;
        uint32_t child_node = head && void_vm_readable(head, 4) ? MEM32(head) : 0;
        for (unsigned i = 0; child_node && child_node != head && i < 128 && void_vm_readable(child_node, 12);
             ++i, child_node = MEM32(child_node)) {
            uint32_t child = MEM32(child_node + 8);
            if (void_vm_readable(child, 0xEC) && MEM32(child + 0x10) == id && MEM32(child + 0x58) == pie) {
                label = touch_pie_label(child); break;
            }
        }
        char hex[1025] = "";
        int decoded = 0;
        if (label && void_vm_readable(label, 0xB0)) {
            for (unsigned offset = 0x60; offset <= 0x90; offset += 4) {
                uint32_t string = label + offset;
                if (MEM32(string) != (cs ? 0x012B53A0u : 0xA0D9B470u)) continue;
                uint32_t text = MEM32(string + 4), length;
                if (cs) length = MEM32(string + 8) - text;
                else {
                    length = MEM32(string + 0x14);
                    if (MEM32(string + 0x18) <= 15) text = string + 4;
                }
                if (length > 512 || !void_vm_readable(text, length)) break;
                static const char digits[] = "0123456789abcdef";
                for (uint32_t j = 0; j < length; ++j) {
                    unsigned c = MEM8(text + j); hex[j * 2] = digits[c >> 4]; hex[j * 2 + 1] = digits[c & 15];
                }
                hex[length * 2] = 0; decoded = 1; break;
            }
        }
        void_log("[pie-inspect] index=%u id=%08X label=%08X decoded=%d text=%s rect=%d,%d,%d,%d",
                 count, id, label, decoded, hex, label ? (int)MEM32(label + 0x24) : 0,
                 label ? (int)MEM32(label + 0x28) : 0, label ? (int)MEM32(label + 0x2C) : 0,
                 label ? (int)MEM32(label + 0x30) : 0);
    }
    void_log("[pie-inspect] count=%u complete=%d", count, node == sentinel);
}
