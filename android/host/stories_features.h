/* CS -> PS/LS native bindings. See build/gen114/stories/ disassembly evidence.
 * Module builders rename definitions only: all direct and virtual callers
 * enter these wrappers, which retain the original guest ABI. */
#ifndef STORIES_FEATURES_H
#define STORIES_FEATURES_H
#ifdef VOID_PETSTORIES
/* Identity aliases declare native overrides to module builders and sharing census. */
/* Copied shipped-data mask setter capture wrapper. */
#define sub_00E1A042 sub_00E1A042
#define sub_00DDE930 sub_00DDE930
#define sub_00DE6903 sub_00DE6903
#define sub_0040FB80 sub_0040FB80
#define sub_004C4DA8 sub_004C4DA8
#define sub_004C066E sub_004C066E
#define sub_004C305F sub_004C305F
#define sub_0060C570 sub_0060C570
#define sub_0058E1C0 sub_0057E4EA
#define sub_0058E485 sub_0057E787
#define sub_00F1A4D0 sub_00EACF50
#define sub_006CA77E sub_006AF125
#define sub_006CA0FB sub_006AEAA6
#define sub_006D6DCB sub_006BB733
/* Font Begin, End, Draw, atlas draw, destructor and atlas bitmap (sims2_ui_quality.c). */
#define sub_A08C2670 sub_00901190
#define sub_A08C2670_lifted sub_00901190_lifted
#define sub_A08C27E0 sub_00900D60
#define sub_A08C27E0_lifted sub_00900D60_lifted
#define sub_A08C2840 sub_00901650
#define sub_A08C2840_lifted sub_00901650_lifted
#define sub_A08BB970 sub_00904AF0
#define sub_A08BB970_lifted sub_00904AF0_lifted
#define sub_A090A94E sub_00DB9D4A
#define sub_A090A94E_lifted sub_00DB9D4A_lifted
#define sub_A08C58C0 sub_008FD4B0
#define sub_A08C58C0_lifted sub_008FD4B0_lifted
#elif defined(VOID_LIFESTORIES)
/* Identity aliases declare native overrides to module builders and sharing census. */
/* Copied shipped-data mask setter capture wrapper. */
#define sub_00DA90E6 sub_00DA90E6
#define sub_00D6D659 sub_00D6D659
#define sub_00D7623F sub_00D7623F
#define sub_0040F7DB sub_0040F7DB
#define sub_004B822B sub_004B822B
#define sub_004B3D6B sub_004B3D6B
#define sub_004B6562 sub_004B6562
#define sub_005DE998 sub_005DE998
#define sub_0058E1C0 sub_005618F1
#define sub_0058E485 sub_00561B8E
#define sub_00F1A4D0 sub_00E3A250
#define sub_006CA77E sub_0067BAD5
#define sub_006CA0FB sub_0067B456
#define sub_006D6DCB sub_00687C34
/* Font Begin, End, Draw, atlas draw, destructor and atlas bitmap (sims2_ui_quality.c). */
#define sub_A08C2670 sub_008B9B20
#define sub_A08C2670_lifted sub_008B9B20_lifted
#define sub_A08C27E0 sub_008B96F0
#define sub_A08C27E0_lifted sub_008B96F0_lifted
#define sub_A08C2840 sub_008B9FE0
#define sub_A08C2840_lifted sub_008B9FE0_lifted
#define sub_A08BB970 sub_008BD350
#define sub_A08BB970_lifted sub_008BD350_lifted
#define sub_A090A94E sub_00D48DC9
#define sub_A090A94E_lifted sub_00D48DC9_lifted
#define sub_A08C58C0 sub_008B5E60
#define sub_A08C58C0_lifted sub_008B5E60_lifted
#else
#endif
int s2_stories_picture_ready(void);
void s2_stories_display_init(const char *profile);
#endif
