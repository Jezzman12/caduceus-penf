/* Linker layout for Caduceus PEN-F v0.6.0-dof (build 3101, layered on PEN-F HSL)
 * Zero runtime writes to flash-loaded image RAM, strict boot section-order safety,
 * AND 100% pure fishcu HSL preserved on COLOR (mode 11). All Caduceus FX operate
 * strictly on Color Creator / CRT (mode 9) driven by C:\PENFMOD\LOOKS.BIN (PFCR v1).
 * - State handle (u16) lives in boot-zeroed uncached .bss padding at 0xa1c58406.
 *   Stores ((P - pool2_base) >> 6) + 1 in [1, 0x2a2b].
 * - PFCR v1 table (up to 39 x 112 B + 64 B header = 4432 B) lives in a kept Class-2
 *   uncached heap block (8192 B) inside [0xa142c540, 0xa14d9000) from malloc(8192).
 */
SECTIONS {
    /* 1. Hook sites in Sec 2 / Sec 3 / Sec 4 / Sec 5 */
    .sd_hook        0x602ED5FB : { *(.sd_hook) }
    .mix_hook       0x604F4649 : { *(.mix_hook) }
    .curve_hook     0x604F609D : { *(.curve_hook) }
    .curve_btst_fix 0x604F60F1 : { *(.curve_btst_fix) } /* add Hue/Vivid bit 24 to LV refresh */
    .split_hook     0x604F62D7 : { *(.split_hook) }
    .wl_hook        0x604C58A0 : { *(.wl_hook) }
    .csel_hook      0x604FB880 : { *(.csel_hook) }
    .crt_wb_hook    0x604FBE71 : { *(.crt_wb_hook) }    /* mode 9 (CRT) Live View + Still WB hook */
    .c11_jtbl       0x6062809C : { *(.c11_jtbl) }      /* mode 9 (CRT) in c11_jtbl */
    .wl_fast_jtbl   0x60626B4C : { *(.wl_fast_jtbl) }  /* mode 9 (CRT) in wl_fast_jtbl */
    .crt_tint_jtbl  0x6062EB40 : { *(.crt_tint_jtbl) } /* mode 9 (CRT) tint lookup */
    .hsl_crt_hook   0x604F7526 : { *(.hsl_crt_hook) }  /* mode != 11 branch in 0x604f747f */
    .exif_hook      0x6054EDEF : { *(.exif_hook) }
    .sdk_api_kill   0x6097FB20 : { *(.sdk_api_kill) }
    .hud_hook       0x60BB9377 : { *(.hud_hook) }       /* Panel 10 Focus Distance Bar + DoF */
    .str_hook       0x60BCB228 : { *(.str_hook) }
    .pb_picmode_imm 0x60BE61AE : { *(.pb_picmode_imm) } /* Playback INFO Color Creator -> 0x7cc0 */
    .crt_upd1_hook  0x60C17373 : { *(.crt_upd1_hook) } /* CRT wheel native child[11] label #1 */
    .crt_upd2_hook  0x60C17415 : { *(.crt_upd2_hook) } /* CRT wheel native child[11] label #2 */

    /* 2. Free 0-xref FF gaps strictly inside Sec 1..3 (loaded BEFORE Sec 4..8!) */
    .split_tramp    0x601CAA08 : { *(.split_tramp) }   /* Sec 1 gap A: max 72 B */
    .curve_tramp    0x601CAFB8 : { *(.curve_tramp) }   /* Sec 1 tail:  max 72 B */
    .wl_tramp       0x60427C34 : { *(.wl_tramp) }      /* Sec 2 gap A: max 60 B */
    .c11_tint_tramp 0x60427E78 : { *(.c11_tint_tramp) }/* Sec 2 gap B: max 88 B */
    .sd_trampoline  0x60427FB0 : { *(.sd_trampoline) } /* Sec 2 tail:  max 52 B */
    .exif_tramp     0x60427FE4 : { *(.exif_tramp) }    /* Sec 2 tail:  max 28 B */
    .hsl_crt_tramp  0x6067D5CC : { *(.hsl_crt_tramp) } /* Sec 3 gap B: max 60 B */
    .crt_wb_tramp   0x6067DFC0 : { *(.crt_wb_tramp) }  /* Sec 3 gap C: max 64 B */
    .csel_tramp     0x6069B26C : { *(.csel_tramp) }    /* Sec 3 gap A: max 68 B */
    .mix_trampoline 0x6069B7BC : { *(.mix_trampoline) }/* Sec 3 tail:  max 68 B */

    /* 3. Sec 4 dead sdk-api table cave (ZERO 4-alias xrefs, 16 B guards, < 0x60a50000!) */
    .sec4_crt_ui    0x60987100 : { *(.sec4_crt_ui) }   /* Sec 4 cave:  max 1724 B */
    .sec4_crt_sd    0x609877E0 : { *(.sec4_crt_sd) }   /* Sec 4 cave2: max 1184 B */

    /* 4. Sec 6 tail & Sec 8 caves (only entered when sec_loaded_mask == 0xff!) */
    .sec6_tables    0x610F1E58 : { *(.wl_fast_code) *(.cad_tables) } /* Sec 6 tail: max 424 B */
    .hud_movp_nul   0x61158E47 : { *(.hud_movp_nul) }                /* "movp\n\0" (6 B, 1 xref at +0) */
    .hud_rodata     0x61158E50 : { *(.hud_rodata) }                  /* Sec 8 movp cave: max 844 B */
    .cad_code       0x6115B020 : { *(.cad_code) *(.cad_fx) }         /* Sec 8 tail: max 2016 B */
}

/* Proven-writable, boot-zeroed uncached .bss state handle (u16) */
bss_state_handle   = 0xa1c58406;

/* Verified PEN-F 3101 Class-2 uncached heap pool (stock_malloc 2049..16384 B, 0x60023733)
 * 42 blocks x 16448 B (0x4040) stride in [0xa142c540, 0xa14d9000), span 0xaca00.
 * Shifted handle ((ptr - pool2_base) >> 6) + 1 ranges [1, 0x2a2b] (max_sh6 = 0x2a2a).
 */
pool2_base         = 0xa142c540;
pool2_max_sh6      = 0x2a2a;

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
stock_lang_get        = 0x60bcb23f;
stock_play_exif_ascii = 0x602fd0e4;

/* Work-list, Combiner, 12-sector HSL & CRT tint stock targets */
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
stock_c11_crt      = 0x604ea56e;
stock_c11_init     = 0x604e9fc8;
stock_c11_tail     = 0x604eabb1;
stock_crt_tint     = 0x604f256e;
crt_tint_ret       = 0x604f265f;
crt_wb_stock_cont  = 0x604fbe87;
crt_wb_skip        = 0x604fc21f;
stock_hsl_builder  = 0x604f7272;
stock_color_table  = 0x60622d74;
stock_color_cnt    = 0x60623944;
hsl_crt_stock_cont = 0x604f752f;
hsl_crt_done_ret   = 0x604f756f;

/* Verified PEN-F 3101 UI & native child[11] bottom-bar text widget helpers */
active_editor_key  = 0x6161b81c;
fishcu_upd_fn      = 0x60fdc4e3;
crt_upd1_resume    = 0x60c17378;
crt_upd2_resume    = 0x60c1741a;
stock_lbl_settext          = 0x60c00c52;
stock_lbl_setcolor         = 0x60cfcb35;
stock_win_setvis           = 0x60cfcb51;

/* Verified PEN-F 3101 Live-View Focus Distance Bar + DoF symbols */
stock_gui_event_filter     = 0x60d12112;
hud_hook_resume            = 0x60bb937e;
stock_get_gscreen          = 0x60be8d1a;
stock_create_instance      = 0x60be8d31;
stock_panel_addchild       = 0x60bbe712;
stock_panel_getchild       = 0x60bbe7ee;
stock_gcontrol_oncreate    = 0x60bc0074;
stock_img_sethandle        = 0x60bfd408;
stock_digit_settext        = 0x60bfc1b1;
stock_win_isvis            = 0x60bb9bfb;
stock_lens_info_get        = 0x6015c8fd;
stock_get_eff_focal_halfmm = 0x601871c7;
stock_av_to_f256           = 0x605d7363;
