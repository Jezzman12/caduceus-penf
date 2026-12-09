/* Linker layout for Caduceus PEN-F v0.4 (build 3101, layered on PEN-F HSL)
 * Zero runtime writes to flash-loaded image RAM, AND strict boot section-order
 * safety: EVERY trampoline called from Sec 2/3 resides inside Sec 1..3 FF gaps,
 * strictly within hardware section-loader bounds (0x600420c0).
 * - State handle (u16) lives in boot-zeroed uncached .bss padding at 0xa1c58406.
 * - Multi-bank v3/v4 look table + active UTF-16LE labels live in a kept Class-1
 *   uncached heap block (2048 B) inside [0xa15f1800, 0xa15fc540) from malloc(2048).
 */
SECTIONS {
    /* 1. Hook sites in Sec 2 / Sec 3 */
    .sd_hook        0x602ed5fb : { *(.sd_hook) }
    .mix_hook       0x604f4649 : { *(.mix_hook) }
    .curve_hook     0x604f609d : { *(.curve_hook) }
    .split_hook     0x604f62d7 : { *(.split_hook) }
    .wl_hook        0x604c58a0 : { *(.wl_hook) }
    .csel_hook      0x604fb880 : { *(.csel_hook) }
    .c11_jtbl       0x606280ac : { *(.c11_jtbl) }
    .wl_fast_jtbl   0x60626b5c : { *(.wl_fast_jtbl) }
    .exif_hook      0x6054edef : { *(.exif_hook) }

    /* 1b. Hook sites in Sec 4 / Sec 5 (v0.4 Bank Switcher & LCD Naming) */
    .sdk_api_kill   0x6097fb20 : { *(.sdk_api_kill) }
    .key_hook       0x60bb0824 : { *(.key_hook) }
    .str_hook       0x60bcb228 : { *(.str_hook) }

    /* 2. Free 0-xref FF gaps strictly inside Sec 1..3 (loaded BEFORE Sec 4..8!) */
    .split_tramp    0x601caa08 : { *(.split_tramp) }   /* Sec 1 gap A: max 72 B */
    .curve_tramp    0x601cafb8 : { *(.curve_tramp) }   /* Sec 1 tail:  max 72 B */
    .wl_tramp       0x60427c34 : { *(.wl_tramp) }      /* Sec 2 gap A: max 60 B */
    .wb_c11_tramp   0x60427e78 : { *(.wb_c11_tramp) }  /* Sec 2 gap B: max 88 B */
    .sd_trampoline  0x60427fb0 : { *(.sd_trampoline) } /* Sec 2 tail:  max 52 B (< 0x60427fe4) */
    .exif_tramp     0x60427fe4 : { *(.exif_tramp) }    /* Sec 2 tail:  max 28 B (< 0x60428000 loaded!) */
    .csel_tramp     0x6069b26c : { *(.csel_tramp) }    /* Sec 3 gap A: max 68 B (csel + wl_fast) */
    .mix_trampoline 0x6069b7bc : { *(.mix_trampoline) }/* Sec 3 tail:  max 68 B */

    /* 3. Sec 4 dead sdk-api table cave (ZERO 4-alias xrefs, 16 B guards, < 0x60a50000!) */
    .sec4_v04       0x60987100 : { *(.sec4_v04) }      /* Sec 4 cave:  max 1724 B (..0x609877bc) */
    .sec4_v04b      0x609877e0 : { *(.sec4_v04b) }     /* Sec 4 cave2: max 1184 B (..0x60987c80) */

    /* 4. Sec 6 tail & Sec 8 tail (only entered when sec_loaded_mask == 0xff!) */
    .wb_stub        0x610f1e58 : { *(.wb_stub) *(.wl_fast_code) *(.cad_tables) } /* Sec 6 tail: max 424 B (< 0x610f2000 loaded!) */
    .cad_code       0x6115b020 : { *(.cad_code) *(.cad_fx) }    /* Sec 8 tail: max 2016 B (< 0x6115b800 loaded!) */
}

/* Proven-writable, boot-zeroed uncached .bss state handle (u16) */
bss_state_handle   = 0xa1c58406;

/* Verified PEN-F 3101 Class-1 uncached heap pool (stock_malloc 129..2048 B)
 * 21 blocks x 2112 B stride in [0xa15f1800, 0xa15fc540), span 0xad40.
 * Requesting 2048 B => max valid start offset = 0xad40 - 0x800 = 0xa540.
 */
pool1_base         = 0xa15f1800;
pool1_max_off      = 0xa540;

/* Verified PEN-F 3101 stock globals */
sec_loaded_mask    = 0xa1c58404;
event_mgr_ptr      = 0x61600c24;
media_stat_0       = 0x616022b0;
media_stat_1       = 0x616022b8;
media_stat_2       = 0x616022c0;
media_stat_3       = 0x616022c8;
lang_str_tables    = 0x6161886c;

/* Verified PEN-F 3101 stock functions & resume points */
stock_event_filter = 0x602edc04;
sd_hook_resume     = 0x602ed600;
stock_matrix_mul   = 0x604f41b9;
stock_matrix_pack  = 0x604f4418;
mix_hook_resume    = 0x604f464e;
stock_gamma_select = 0x604f5b17;
stock_gamma_pick   = 0x604f5ac8;
stock_gamma_var    = 0x604fbb6d;
curve_hook_resume  = 0x604f60a2;
stock_gamma_write  = 0x604f5f7b;
split_hook_resume  = 0x604f62dc;
stock_prop_get     = 0x600750ee;
stock_live_get     = 0x602f024a;
stock_get_tid      = 0x60031be2;
stock_malloc       = 0x60023459;
stock_free         = 0x60023498;
stock_fopen        = 0x60599595;
stock_fclose       = 0x6059959e;
stock_fwrite       = 0x60599615;
stock_fread        = 0x60599715;
stock_fseek        = 0x60599804;
stock_lang_get     = 0x60bcb23f;
key_disp_resume    = 0x60bb082b;

/* Work-list & Combiner stock targets */
wl_hash_dispatch   = 0x604c58a7;
wl_default_path    = 0x604c5d33;
wl_after_grain     = 0x604c5d68;
wl_dev_entry       = 0x604c4c84;
wl_dev_post        = 0x604c4db4;
wl_fast_bypass     = 0x604c4c03;
wl_fast_return1    = 0x604c4c06;
csel_mono_path     = 0x604fb918;
csel_ret_32        = 0x604fb930;
csel_next_case     = 0x604fb887;
stock_c11_handler  = 0x604ea5a8;
stock_c11_init     = 0x604e9fc8;
stock_c11_tail     = 0x604eabb1;
