/* Linker layout for Caduceus PEN-F v0.1 (build 3101, layered on PEN-F HSL) */
SECTIONS {
    .sd_hook        0x602ed5fb : { *(.sd_hook) }
    .mix_hook       0x604f4649 : { *(.mix_hook) }
    .sd_trampoline  0x60427fb0 : { *(.sd_trampoline) }
    .mix_trampoline 0x6069b7bc : { *(.mix_trampoline) }
    .cad_code       0x6115b020 : { *(.cad_code) }
    .cad_state      0x6115b700 : { *(.cad_state) }
}

state_uncached     = 0xa115b700;

/* Verified PEN-F 3101 stock symbols */
stock_event_filter = 0x602edc04;
sd_hook_resume     = 0x602ed600;
stock_matrix_mul   = 0x604f41b9;
stock_matrix_pack  = 0x604f4418;
mix_hook_resume    = 0x604f464e;
stock_live_get     = 0x602f024a;
stock_malloc       = 0x60023459;
stock_free         = 0x60023498;
stock_fopen        = 0x60599595;
stock_fclose       = 0x6059959e;
stock_fread        = 0x60599715;
stock_fseek        = 0x60599804;
