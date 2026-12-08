/* Linker layout for Caduceus PEN-F v0.2 (build 3101, layered on PEN-F HSL)
 * Zero runtime writes to flash-loaded image RAM:
 * - State handle (u16) lives in boot-zeroed uncached .bss padding at 0xa1c58406.
 * - Loaded 3x3 colour matrices live in a kept Class-0 uncached heap block
 *   inside [0xa1221fc0, 0xa122a540) returned by stock_malloc(128).
 */
SECTIONS {
    .sd_hook        0x602ed5fb : { *(.sd_hook) }
    .mix_hook       0x604f4649 : { *(.mix_hook) }
    .sd_trampoline  0x60427fb0 : { *(.sd_trampoline) }
    .mix_trampoline 0x6069b7bc : { *(.mix_trampoline) }
    .cad_code       0x6115b020 : { *(.cad_code) }
}

/* Proven-writable, boot-zeroed uncached .bss state handle (u16)
 * Padding immediately after section-loader bytes 0xa1c58404 / 0xa1c58405.
 */
bss_state_handle   = 0xa1c58406;

/* Verified PEN-F 3101 Class-0 uncached heap pool (stock_malloc <= 128 B) */
pool0_base         = 0xa1221fc0;
pool0_max_off      = 0x8500;    /* 0xa122a4c0 + 128 == 0xa122a540 (pool end) */

/* Verified PEN-F 3101 stock symbols & globals */
sec_loaded_mask    = 0xa1c58404;
event_mgr_ptr      = 0x61600c24; /* OlyHfwEventManager* (+172 = u16 HLS_EVENT tid) */
media_stat_0       = 0x616022b0;
media_stat_1       = 0x616022b8;
media_stat_2       = 0x616022c0;
media_stat_3       = 0x616022c8;

stock_event_filter = 0x602edc04;
sd_hook_resume     = 0x602ed600;
stock_matrix_mul   = 0x604f41b9;
stock_matrix_pack  = 0x604f4418;
mix_hook_resume    = 0x604f464e;
stock_live_get     = 0x602f024a;
stock_get_tid      = 0x60031be2;
stock_malloc       = 0x60023459;
stock_free         = 0x60023498;
stock_fopen        = 0x60599595;
stock_fclose       = 0x6059959e;
stock_fread        = 0x60599715;
stock_fseek        = 0x60599804;
