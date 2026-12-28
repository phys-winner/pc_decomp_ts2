#ifndef S2_STORIES_CATALOG_H
#define S2_STORIES_CATALOG_H
#include <stdint.h>
typedef struct {
    uint32_t catalog_vt,card_vt,popup_vt,adapter_vt,prepare,show,pause_timer;
    uint16_t products,products_end,adapter_field,selection;
    unsigned prepare_argc,restore_selection;
    uint32_t button_vt;
    /* Cell index interface: its IID and the vtable slot of its zero-argument getter. Per edition and
     * proved in the edition's own image: the buy/build catalog class makes only cells that answer IID 0BD78A90;
     * the product index getter is slot 0x64 on CS (+48) and PS (+3C), slot 0x38 on LS (+3C). Slot 0x38 of the
     * CS/PS cell is a ret-8 stub (guest trap); IID EC703B8F belongs to the cells of another catalog class
     * (PS 01146DC8, CS 011BD650), which the catalog_vt check never admits. */
    uint32_t thumbnail_iid;
    uint16_t thumbnail_index_slot;
    uint16_t owner;               /* catalogue member that holds its window: CS/PS +54, LS +E4 (LS +54 is a byte flag) */
    uint32_t clear;               /* CS/PS: ClearSelection, as Legacy A07486C3; LS: the selection setter (index, 0, 0) */
} s2_catalog_binding;
typedef int (*s2_catalog_guard)(void *);
typedef struct {
    uint32_t button,window,manager,root,catalog,thumbnail,index,product;
} s2_catalog_scope;
const s2_catalog_binding *s2_catalog_binding_current(void);
int s2_catalog_target(const s2_catalog_binding *,uint32_t,uint32_t,uint32_t,s2_catalog_scope *);
int s2_catalog_info_shared(const s2_catalog_binding *,const s2_catalog_scope *,s2_catalog_guard,void *);
int s2_catalog_clear_shared(const s2_catalog_binding *,const s2_catalog_scope *);
int s2_catalog_explicit(uint32_t);
int s2_catalog_preparing(void);
void s2_catalog_prepare_scope(int enter);
int s2_catalog_card_frame(uint32_t window);
void s2_catalog_show_explicit(const s2_catalog_binding *,uint32_t popup,uint32_t manager);
int s2_catalog_install(const s2_catalog_binding *);
void s2_catalog_context(unsigned);
#endif
