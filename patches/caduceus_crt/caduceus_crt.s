/* Caduceus for Olympus PEN-F v0.6.0-dof (build 3101, layered on PEN-F HSL alpha-20261017)
 *
 * Clean dual-mode architecture:
 *   - Front dial COLOR (mode 11): 100% pure fishcu HSL (0x604f7506) + stock ISP/UI/Trash/WB.
 *   - Front dial CRT   (mode 9) : Driven by C:\PENFMOD\LOOKS.BIN (PFCR v1, loaded on half-shutter in CRT):
 *       * Color Creator Hue 1..29 (Vivid != -4): 29 color film presets
 *       * Color Creator Hue 1..10 (Vivid == -4): 10 monochrome (B&W) film presets
 *       * Color Creator Hue 0                  : stock Color Creator pass-through
 *     Every active CRT preset supports:
 *       0. Neutralizing stock CRT tint lookup (0x6062eb40 -> NULL)
 *       1. Full 12-sector HSL (native builder 0x604f7272 + H/L LUTs -7..+7)
 *       2. 3x3 Colour Mix / Monochrome channel mixer (hardware matmul, row sums = 256 -> 128)
 *       3. Base Curve (7 hardware gamma rows)
 *       4. Split Toning (12-colour Shadows & Highlights, 10-bit RGB gamma bend)
 *       5. Hardware Film Grain (single-pass combiner 32, strength 1..3)
 *       6. Hardware Bloom, Clarity & Tinted Halation (Soft Focus 0x80 + Combiner 11 weights)
 *       7. LCD / SCP preset naming on string IDs 1270 / 2323 & EXIF preset tagging
 *       8. WB sites left 100% stock (--no-wb safety isolation)
 *
 * Hard safety invariants:
 *   - ZERO runtime writes into flash-loaded firmware image RAM.
 *   - No mul/mulu/div/divu/setlb/udf/break/0xfb instructions.
 *   - Boot-safe: every trampoline checks (sec_loaded_mask) == 0xFF and valid shifted
 *     Class-2 handle in bss_state_handle (0xa1c58406) before branching into Sec 4/6/8.
 *   - Full HLS_EVENT task-ID + SD MOUNT OK (0xF000) + PictureMode==9 (CRT) gate in sd_load_looks.
 */

/* ==================== 1. HOOK SITES ==================== */

.section .sd_hook,"ax"
    jmp sd_trampoline

.section .mix_hook,"ax"
    jmp mix_trampoline

.section .curve_hook,"ax"
    jmp curve_trampoline

.section .curve_btst_fix,"a"
    .byte 0x05

.section .split_hook,"ax"
    jmp split_trampoline

.section .wl_hook,"ax"
    jmp wl_trampoline
    nop
    nop

.section .csel_hook,"ax"
    jmp csel_trampoline
    nop
    nop

.section .crt_wb_hook,"ax"
    jmp crt_wb_trampoline
    .rept 17
    nop
    .endr

.section .c11_jtbl,"a"
    .long c11_trampoline

.section .wl_fast_jtbl,"a"
    .long wl_fast_trampoline

.section .crt_tint_jtbl,"a"
    .long crt_tint_trampoline

.section .hsl_crt_hook,"ax"
    jmp hsl_crt_trampoline
    nop
    nop
    nop
    nop

.section .exif_hook,"ax"
    call exif_tramp,[d2,d3],12

.section .sdk_api_kill,"a"
    .long kh_ret0

.section .hud_hook,"ax"
    jmp hud_hook
    nop
    nop

.section .str_hook,"ax"
    jmp str_name_hook
    .rept 17
    nop
    .endr

.section .pb_picmode_imm,"ax"
    /* Playback detail [GUI App picmode] case 22 (Color Creator, 0x60be61ae):
     * replace `mov 1270,d3` (2f f6 04) with private sentinel ID 0x7cc0 (2f c0 7c)
     * so Playback INFO reads each photo's own EXIF ImageDescription (0x010E).
     */
    mov 0x7cc0,d3

.section .crt_upd1_hook,"ax"
    jmp crt_upd_73

.section .crt_upd2_hook,"ax"
    jmp crt_upd_15

/* ==================== 2. TRAMPOLINES (SEC 1..3 FF GAPS ONLY!) ==================== */

.section .curve_tramp,"ax"
.global curve_trampoline
curve_trampoline:
    call stock_gamma_select,[d2,d3,a2,a3],28
    mov (56,sp),a0
    mov (48,a0),d1
    cmp 9,d1
    bne curve_tramp_ret
    movbu (sec_loaded_mask),d1
    cmp 0xff,d1
    bne curve_tramp_ret
    movhu (bss_state_handle),d1
    add -1,d1
    cmp pool2_max_sh6,d1
    bhi curve_tramp_ret
    jmp curve_apply
curve_tramp_ret:
    jmp curve_hook_resume

.section .sd_trampoline,"ax"
.global sd_trampoline
sd_trampoline:
    cmp 0x02000100,d0
    bne sd_tramp_stock
    mov (sec_loaded_mask),d1
    cmp 0xff,d1
    bne sd_tramp_stock
    movhu (bss_state_handle),d1
    cmp 0,d1
    bne sd_tramp_stock
    call sd_load_looks,[d2,d3,a2,a3],44
    mov (52,sp),d0
sd_tramp_stock:
    call stock_event_filter,[],4
    jmp sd_hook_resume

.section .exif_tramp,"ax"
.global exif_tramp
exif_tramp:
    mov (sec_loaded_mask),d2
    mov d2,d3
    extb d3
    cmp -1,d3
    bne exif_tramp_stock
    cmp 255,d2
    bls exif_tramp_stock
    jmp exif_get
exif_tramp_stock:
    jmp stock_prop_get

.section .mix_trampoline,"ax"
.global mix_trampoline
mix_trampoline:
    cmp 9,d3
    bne mix_tramp_stock
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne mix_tramp_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi mix_tramp_stock
    jmp mix_apply
mix_tramp_stock:
    call stock_matrix_pack,[d2,a2,a3],12
    jmp mix_hook_resume

.section .split_tramp,"ax"
.global split_trampoline
split_trampoline:
    call stock_gamma_write,[d3,a2,a3],24
    mov (56,sp),a0
    mov (48,a0),d0
    cmp 9,d0
    bne split_tramp_ret
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne split_tramp_ret
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi split_tramp_ret
    jmp split_apply
split_tramp_ret:
    jmp split_hook_resume

.section .wl_tramp,"ax"
.global wl_trampoline
wl_trampoline:
    cmp 12,d1
    bcc wl_to_hash
    cmp 9,d1
    bne wl_to_def
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne wl_to_def
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi wl_to_def
    jmp wl_apply
wl_to_hash:
    jmp wl_hash_dispatch
wl_to_def:
    jmp wl_default_path

.section .hsl_crt_tramp,"ax"
.global hsl_crt_trampoline
hsl_crt_trampoline:
    cmp 9,d1
    bne hsl_tramp_stock
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne hsl_tramp_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi hsl_tramp_stock
    jmp hsl_crt_apply
hsl_tramp_stock:
    mov (56,a2),d0
    btst 0x0064202e,d0
    jmp hsl_crt_stock_cont

.section .csel_tramp,"ax"
.global csel_trampoline, wl_fast_trampoline
csel_trampoline:
    cmp 12,d0
    beq csel_to_mono
    cmp 9,d0
    bne csel_to_next
    mov (a2),a0
    movhu (12,a0),d0
    cmp 2306,d0
    beq csel_to_32
    mov 9,d0
csel_to_next:
    jmp csel_next_case
csel_to_mono:
    jmp csel_mono_path
csel_to_32:
    jmp csel_ret_32

wl_fast_trampoline:
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne wl_fast_ret1
    movhu (bss_state_handle),d0
    cmp 0,d0
    beq wl_fast_ret1
    jmp wl_fast_check
wl_fast_ret1:
    jmp wl_fast_return1

.section .c11_tint_tramp,"ax"
.global c11_trampoline, crt_tint_trampoline
c11_trampoline:
    mov (48,a2),d0
    cmp 9,d0
    bne c11_to_stock
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne c11_to_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi c11_to_stock
    jmp c11_apply
c11_to_stock:
    jmp stock_c11_crt

crt_tint_trampoline:
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne crt_tint_to_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi crt_tint_to_stock
    jmp crt_tint_apply
crt_tint_to_stock:
    jmp stock_crt_tint

.section .crt_wb_tramp,"ax"
.global crt_wb_trampoline
crt_wb_trampoline:
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne crt_wb_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi crt_wb_stock
    jmp crt_wb_apply
crt_wb_stock:
    mov (88,sp),d0
    cmp 0,d0
    beq crt_wb_to_skip
    cmp 9,a3
    bne crt_wb_to_skip
    movbu (104,sp),d3
    mov 256,a0
    jmp crt_wb_stock_cont
crt_wb_to_skip:
    jmp crt_wb_skip

/* ==================== 3. SEC 6 WL_FAST + TABLES ==================== */

.section .wl_fast_code,"ax"
.global wl_fast_check
.balign 4
wl_fast_check:
    /* STILL-ONLY gate at 0x604c4b3f for CRT (mode 9): d1 = *(u16*)(JOB+20).
     * Preserve MDR & sp because 0x604c4c08 returns via retf [d2,d3,a2,a3],20.
     * Only bypass fast-path when (job_type & 0x0ff0) == 0, (job_type & 0xf) <= 1,
     * AND active CRT slot enables Grain (16) or Bloom/Halation/Clarity (32).
     */
    mov 4080,d0
    and d1,d0
    bne wl_fc_ret1
    mov 15,d0
    and d1,d0
    cmp 1,d0
    bhi wl_fc_ret1

    add -8,sp
    mov mdr,d0
    mov d0,(4,sp)
    mov 48,d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    mov (4,sp),d0
    mov d0,mdr
    add 8,sp
    cmp 0,a0
    beq wl_fc_ret1
    jmp wl_fast_bypass
wl_fc_ret1:
    jmp wl_fast_return1

.section .cad_tables,"a"
.global wb_mul_q8
.balign 4
curve_rows:
    .long 0x6062f288                    /* 1: standard */
    .long 0x6062f2c8                    /* 2: auto */
    .long 0x6062f2e8                    /* 3: pale */
    .long 0x6062f308                    /* 4: light */
    .long 0x6062f388                    /* 5: pop */
    .long 0x6062f2a8                    /* 6: flat */
    .long 0x6062f2a8                    /* 7: log */

st_k:
    /* Caduceus for OM-3 v0.26 st_k (12 colours x R,G,B) */
    .byte   7,   7, -57                 /* 0: Yellow */
    .byte  26,  -4, -47                 /* 1: Orange */
    .byte  37, -12, -33                 /* 2: Orange-red */
    .byte  43, -18, -18                 /* 3: Red */
    .byte  39, -26,  29                 /* 4: Magenta */
    .byte  17, -19,  53                 /* 5: Violet */
    .byte -11,  -5,  56                 /* 6: Blue */
    .byte -33,   9,  39                 /* 7: Blue-cyan */
    .byte -43,  18,  18                 /* 8: Cyan */
    .byte -45,  24,  -5                 /* 9: Green-cyan */
    .byte -36,  25, -36                 /* 10: Green */
    .byte -13,  17, -55                 /* 11: Yellow-green */

.balign 2
bloom_w:
    .hword 942, 881, 819, 748, 666
clarity_w:
    .hword 1100, 1180, 1260, 1340, 1420
.balign 2
wb_mul_q8:
    /* round(256 * (100 + 2*k) / 100) for k = -7..+7 (Olympus WB A-B / G-M step) */
    .hword 220, 225, 230, 236, 241, 246, 251, 256, 261, 266, 271, 276, 282, 287, 292
tint_k:
    .byte  4, 28                        /* 1: Red */
    .byte 16, 24                        /* 2: Amber */
    .byte 10, 16                        /* 3: Warm */
    .byte 24,  6                        /* 4: Cool */

str_looks_path:
    .asciz "C:\\PENFMOD\\LOOKS.BIN"
str_mode_r:
    .asciz "r"
str_ex_uc:
    .asciz "Caduceus "

/* ==================== 4a. SEC 4 UI, EXIF, CRT TINT, 12-SEC HSL ==================== */

.section .sec4_crt_ui,"ax"
.global kh_ret0, str_name_hook, exif_get, crt_tint_apply, crt_wb_apply, hsl_crt_apply, crt_upd_73, crt_upd_15, hue_lut, lightness_lut

kh_ret0:
    clr d0
    rets

/* str_name_hook: at 0x60bcb228 (callers use `call ...,[d2],8`, d0 = u16 string_id -> a0 = UTF-16LE ptr). */
.balign 4
str_name_hook:
    mov d0,d2
    exthu d2

    mov 0x7cc0,d1                       /* Private Playback INFO Color Creator sentinel */
    cmp d1,d2
    beq sn_playback

    mov 1270,d1
    cmp d1,d2
    beq sn_chk_crt
    mov 2323,d1
    cmp d1,d2
    bne str_stock

sn_chk_crt:
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne str_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi str_stock

    mov 111,d0                          /* PictureMode == 9 (CRT) */
    call stock_live_get,[],4
    cmp 9,d0
    bne str_stock

    mov 64,d0                           /* bit 6 = named preset */
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq str_stock

    movhu (80,a0),d0                    /* non-empty UTF-16LE label at rec+80 */
    cmp 0,d0
    beq str_stock
    add 80,a0
    ret [d2],8

sn_playback:
    call pb_exif_to_u16,[d2,d3,a2,a3],20
    cmp 0,a0
    beq sn_pb_fallback
    ret [d2],8
sn_pb_fallback:
    mov 1270,d2                         /* NEVER pass 0x7cc0 to stock table! */

str_stock:
    mov d2,d0
    call stock_lang_get,[],0
    extbu d0
    asl2 d0
    mov lang_str_tables,a0
    mov (d0,a0),a0
    exthu d2
    asl2 d2
    mov (d2,a0),a0
    ret [d2],8

/* pb_exif_to_u16: reads current Playback photo's IFD0 ImageDescription (0x010E)
 * via stock api_play_Get_ExifTag_ASCII(1, 0x010E, 0, 0). Validates 1..12 printable
 * ASCII bytes (rejecting stock "OLYMPUS DIGITAL CAMERA" = 22 chars), trims trailing
 * spaces, and writes UTF-16LE into P + 7040 (uncached Class-2 heap block).
 */
.balign 4
pb_exif_to_u16:
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne pbe_fail
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi pbe_fail

    asl 6,d0
    mov pool2_base,a3
    add d0,a3
    add 7040,a3                         /* a3 = P + 7040 (64 B scratch UTF-16LE buf) */

    mov 1,d0                            /* IFD 1 = IFD0 */
    mov 0x010e,d1                       /* tag 0x010E = ImageDescription */
    mov 0,a0
    mov 0,a1
    call stock_play_exif_ascii,[d2,d3,a2,a3],64
    cmp 0,a0
    beq pbe_fail

    mov a0,a2                           /* a2 = src ASCII ptr */
    clr d2                              /* d2 = length (0..12) */
pbe_scan:
    movbu (a0),d0
    cmp 0,d0
    beq pbe_trim
    cmp 12,d2
    bcc pbe_fail                        /* > 12 chars -> stock/invalid */
    cmp 32,d0
    bcs pbe_fail                        /* control char -> reject */
    cmp 127,d0
    bcc pbe_fail                        /* non-ASCII -> reject */
    add 1,a0
    add 1,d2
    bra pbe_scan

pbe_trim:
    cmp 0,d2
    beq pbe_fail
    mov a2,a0
    add d2,a0
    add -1,a0
    movbu (a0),d0
    cmp 32,d0
    bne pbe_copy_init
    add -1,d2
    bra pbe_trim

pbe_copy_init:
    mov a2,a0
    mov a3,a1
    clr d1
pbe_copy:
    movbu (a0),d0
    movhu d0,(a1)
    add 1,a0
    add 2,a1
    add 1,d1
    cmp d2,d1
    bcs pbe_copy
    clr d0
    movhu d0,(a1)
    mov a3,a0
    ret [d2,d3,a2,a3],20

pbe_fail:
    mov 0,a0
    ret [d2,d3,a2,a3],20

/* exif_get: reached from exif_tramp on capture setup 0x6054edef (key = 0x5ef1). */
.balign 4
exif_get:
    mov a1,d2
    mov (20,sp),a0                      /* cap = caller's (8,sp) */
    call exif_fill,[d2,d3,a2,a3],20
    mov d2,a1
    mov 24305,d0
    clr d1
    mov 0,a0
    jmp stock_prop_get

/* exif_fill: a0 = cap -> writes ImageDescription (cap+1448) & UserComment (cap+2196) in CRT. */
exif_fill:
    mov a0,d2                           /* d2 = cap */
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne ef_done
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi ef_done

    mov 111,d0                          /* PictureMode == 9 (CRT) */
    call stock_live_get,[],4
    cmp 9,d0
    bne ef_done

    mov 64,d0                           /* named preset */
    mov d2,a0
    movbu (18598,a0),d1                 /* Hue (0..29) */
    movbu (18599,a0),d2                 /* Vivid (-4..+3, s8) */
    mov a0,a2                           /* save cap in a2; wait: restore d2=cap below! */
    call get_crt_slot_hv,[d2,d3,a2,a3],20
    cmp 0,a0
    beq ef_done
    mov a2,d2                           /* d2 = cap */
    mov a0,a3                           /* a3 = rec */
    movbu (64,a3),d0                    /* ASCII name at rec+64 */
    cmp 0,d0
    beq ef_done

    /* ImageDescription (cap+1448, 32 B, NUL-padded) */
    mov d2,a0
    add 1448,a0
    mov a3,a1
    add 64,a1
    mov 31,d3
    call exif_cp,[],4
    mov d2,d1
    add 1480,d1
    clr d0
    call exif_fl,[],4

    /* UserComment text (cap+2196, 117 B, space-padded) */
    mov d2,a0
    add 2196,a0
    mov str_ex_uc,a1
    mov 9,d3
    call exif_cp,[],4
    mov a3,a1
    add 64,a1
    mov 16,d3
    call exif_cp,[],4
    mov d2,d1
    add 2313,d1
    mov 32,d0
    call exif_fl,[],4
ef_done:
    ret [d2,d3,a2,a3],20

exif_cp:
    movbu (a1),d0
    cmp 0,d0
    beq ec_done
    cmp 0,d3
    beq ec_done
    add 1,a1
    add -1,d3
    cmp 32,d0
    bcs exif_cp
    cmp 127,d0
    bcc exif_cp
    movbu d0,(a0)
    add 1,a0
    bra exif_cp
ec_done:
    ret [],4

exif_fl:
    mov a0,d3
    cmp d1,d3
    bcc efl_done
    movbu d0,(a0)
    add 1,a0
    bra exif_fl
efl_done:
    ret [],4

/* crt_tint_apply: entered from crt_tint_trampoline (table entry at 0x6062eb40 in 0x604f2489).
 * a3 = R (1074=Hue, 1075=Vivid), MDR live! Returns NULL (a0=0) at 0x604f265f to neutralize CRT tint
 * when a custom PFCR slot is active, or branches to stock_crt_tint (0x604f256e) on Hue 0 / inactive.
 */
.balign 4
crt_tint_apply:
    add -8,sp
    mov mdr,d0
    mov d0,(4,sp)
    clr d0                              /* any active slot */
    movbu (1074,a3),d1                  /* Hue */
    movbu (1075,a3),d2                  /* Vivid */
    call get_crt_slot_hv,[d2,d3,a2,a3],20
    mov (4,sp),d0
    mov d0,mdr
    add 8,sp
    cmp 0,a0
    beq cta_stock
    mov 0,a0                            /* NULL = neutral tint matrix & tables */
    jmp crt_tint_ret
cta_stock:
    jmp stock_crt_tint

/* crt_wb_apply: entered from crt_wb_trampoline (at 0x604fbe71 inside 0x604fbcc8).
 * Handles BOTH Still/CRT capture ((88,sp)!=0, a3==9) AND Live View ((88,sp)==0, live mode==9):
 *   - Bypass stock 30-step CRT red/blue/green WB tint when a custom PFCR slot is active
 *   - Apply active slot's per-preset wb_a/wb_g (rec+62..63) via crt_wb_shift_gains
 */
.balign 4
crt_wb_apply:
    mov (88,sp),d0
    cmp 0,d0
    beq cwa_live

    /* Still / CRT capture path: requires PictureMode (a3) == 9 */
    cmp 9,a3
    bne cwa_skip
    clr d0                              /* req_mask = 0: any active PFCR slot */
    movbu (100,sp),d1                   /* ColorCreatorHue (0..29) */
    movbu (104,sp),d2                   /* ColorCreatorVivid (-4..+3, s8) */
    call get_crt_slot_hv,[d2,d3,a2,a3],20
    cmp 0,a0
    beq cwa_stock
    mov sp,a1                           /* fbcc8 stack frame: (41,a1)=adj, (52,a1)=R, (54,a1)=B */
    call crt_wb_shift_gains,[d2,d3,a2,a3],20
cwa_skip:
    jmp crt_wb_skip                     /* 0x604fc21f: finish without stock 30-step CRT tint */

cwa_live:
    /* Live View / preview path (mode_ptr == 0 from 0x604b7055 <- 0x60538d43) */
    mov 111,d0
    call stock_live_get,[],4
    cmp 9,d0
    bne cwa_skip
    clr d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq cwa_skip
    mov sp,a1
    call crt_wb_shift_gains,[d2,d3,a2,a3],20
    jmp crt_wb_skip

cwa_stock:
    movbu (104,sp),d3
    mov 256,a0
    jmp crt_wb_stock_cont               /* 0x604fbe87: stock Color Creator WB shift */

/* hsl_crt_apply: entered from hsl_crt_trampoline (at 0x604f7526 in 0x604f747f for mode==9).
 * a2 = job struct, a3 = R (1074=Hue, 1075=Vivid), d3 = R+12, MDR live!
 * Builds 12-sector saturation via native 0x604f7272 + injects H/L LUTs -7..+7, or falls back to stock.
 */
.balign 4
hsl_crt_apply:
    add -16,sp
    mov mdr,d0
    mov d0,(4,sp)
    mov d3,(8,sp)

    mov 8,d0                            /* bit 3 = 12-sector HSL */
    movbu (1074,a3),d1
    movbu (1075,a3),d2
    call get_crt_slot_hv,[d2,d3,a2,a3],20
    cmp 0,a0
    beq hca_stock
    mov a0,(12,sp)                      /* save rec ptr */

    /* Call native PEN-F 12-sector builder: 0x604f7272(a0=color_tbl, d0=cnt, a1=sat[12], d1=out_buf) */
    mov a0,a1
    add 26,a1                           /* rec+26 = sat[0..11] */
    mov (12,a2),d1                      /* out_buf */
    movhu (stock_color_cnt),d0
    mov stock_color_table,a0
    call stock_hsl_builder,[d2,d3,a2,a3],96

    /* Apply Hue & Lightness to 12 native records (even OES 0,2,4,6,8,10 then odd 1,3,5,7,9,11) */
    mov (12,a2),a3
    add 0x2b6,a3                        /* out_buf + 0x2b6 */
    mov (12,sp),a1
    add 38,a1                           /* rec+38 = hue[0..11], rec+50 = light[0..11] */
    clr d2
hca_hl_loop:
    movbu (a1),d0
    extb d0
    add 7,d0
    cmp 14,d0
    bls hca_h_ok
    mov 7,d0
hca_h_ok:
    add d0,d0
    mov hue_lut,a0
    movhu (d0,a0),d0
    movhu d0,(a3)

    movbu (12,a1),d0
    extb d0
    add 7,d0
    cmp 14,d0
    bls hca_l_ok
    mov 7,d0
hca_l_ok:
    add d0,d0
    mov lightness_lut,a0
    movhu (d0,a0),d0
    movhu d0,(4,a3)

    add 2,a1
    add 24,a3
    inc d2
    cmp 6,d2
    bne hca_hl_next
    add -11,a1
hca_hl_next:
    cmp 12,d2
    bcs hca_hl_loop

    /* Invalidate cached LUT pointer cleanly like 0x604f7513..0x604f7524 */
    mov (52,a2),a0
    cmp 0,a0
    beq hca_done_ret
    clr d0
    mov d0,(5620,a0)
hca_done_ret:
    mov (4,sp),d0
    mov d0,mdr
    add 16,sp
    jmp hsl_crt_done_ret

hca_stock:
    mov (4,sp),d0
    mov d0,mdr
    mov (8,sp),d3
    add 16,sp
    mov (56,a2),d0
    btst 0x0064202e,d0
    jmp hsl_crt_stock_cont

/* CRT Color Creator wheel update hooks (chaining fishcu_upd_fn 0x60fdc4e3).
 * On active CRT wheel (0x13a8), drives native child[11] text widget (*(a3+836), ID 2396,
 * type 0x8010, Layer 2, font 15/15, left-aligned/valign-center at (20,443,600/680,32) inside
 * the bottom dark bar aligned with RESET / OK HOLD). Zero custom paint hook, native Layer 2
 * clear & Z-order repaint; COLOR (0x13b2..0x13b4) runs fishcu untouched.
 */
.balign 4
crt_upd_73:
    call crt_upd_common,[d2,d3,a2,a3],60
    jmp crt_upd1_resume
crt_upd_15:
    call crt_upd_common,[d2,d3,a2,a3],60
    jmp crt_upd2_resume

crt_upd_common:
    mov a0,a3
    call fishcu_upd_fn,[d2,d3,a2,a3],60
    mov d0,(4,sp)
    movhu (active_editor_key),d0
    cmp 5032,d0                         /* 0x13a8 = CRT wheel */
    bne cuc_ret
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne cuc_ret
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi cuc_ret
    movhu (868,a3),d0                   /* prop179 + 4: preserve any active stock alert (1..11) */
    add -1,d0
    cmp 10,d0
    bls cuc_ret
    mov (836,a3),a2                     /* a2 = child[11] native bottom-bar text widget */
    cmp 0,a2
    beq cuc_ret
    mov 64,d0                           /* bit 6 = named preset */
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq cuc_hide
    movhu (80,a0),d0                    /* non-empty UTF-16LE label at rec+80 */
    cmp 0,d0
    beq cuc_hide
    add 80,a0
    mov a0,a1                           /* a1 = UTF-16LE preset label */
    mov a2,a0                           /* a0 = child[11] */
    call stock_lbl_settext,[d2,d3,a2,a3],24
    mov a2,a0                           /* a0 = child[11] */
    mov 4,d0                            /* crisp white on Layer 2 palette 6 */
    call stock_lbl_setcolor,[d2,a2],12
    mov a2,a0                           /* a0 = child[11] */
    mov 1,d0                            /* show */
    call stock_win_setvis,[d2,d3,a2],16
    bra cuc_ret
cuc_hide:
    mov a2,a0                           /* a0 = child[11] */
    clr d0                              /* hide on Hue 0 / inactive */
    call stock_win_setvis,[d2,d3,a2],16
cuc_ret:
    mov (4,sp),d0
    ret [d2,d3,a2,a3],60

/* ==================== 4b. SEC 4 SD LOADER (PFCR v1: 29 COLOR + 10 B&W) ==================== */

.section .sec4_crt_sd,"ax"
.global sd_load_looks

sd_load_looks:
    /* 1. HLS_EVENT task & SD mount gates */
    mov (event_mgr_ptr),a2
    cmp 0,a2
    beq sd_ret
    movhu (172,a2),d2
    cmp 0,d2
    beq sd_ret
    cmp 0x7fff,d2
    bhi sd_ret

    mov sp,a0
    add 20,a0
    call stock_get_tid,[a2],4
    cmp 0,d0
    bne sd_ret
    movhu (20,sp),d0
    cmp d2,d0
    bne sd_ret

    mov 0xf000,d1
    mov (media_stat_0),d0
    cmp d1,d0
    beq sd_chk_crt
    mov (media_stat_1),d0
    cmp d1,d0
    beq sd_chk_crt
    mov (media_stat_2),d0
    cmp d1,d0
    beq sd_chk_crt
    mov (media_stat_3),d0
    cmp d1,d0
    bne sd_ret

sd_chk_crt:
    /* 2. Only load LOOKS.BIN when dial is in CRT (PictureMode == 9) */
    mov 111,d0
    call stock_live_get,[],4
    cmp 9,d0
    bne sd_ret

    mov 0xffff,d0
    movhu d0,(bss_state_handle)
    clr d0
    mov d0,(4,sp)
    mov d0,(8,sp)

    /* 3. Allocate 8192 B Class-2 uncached heap block (max PFCR = 64 + 39*112 = 4432 B) */
    mov 8192,d0
    call stock_malloc,[],4
    cmp 0,a0
    beq sd_ret
    mov a0,(4,sp)

    mov a0,d0
    mov pool2_base,d1
    sub d1,d0
    mov d0,d1
    and 63,d1
    bne sd_free_ret
    lsr 6,d0
    cmp pool2_max_sh6,d0
    bhi sd_free_ret

    mov str_looks_path,a0
    mov str_mode_r,a1
    call stock_fopen,[],4
    cmp 0,a0
    beq sd_free_ret
    mov a0,(8,sp)

    /* 4. Read & validate 64-byte PFCR v1 header directly into P */
    mov (4,sp),a0
    mov 1,d0
    mov 64,d1
    mov (8,sp),a1
    call stock_fread,[d2,d3,a2,a3],24
    cmp 64,d0
    bne sd_close_ret

    mov (4,sp),a2
    mov (a2),d0
    cmp 0x52434650,d0                   /* 'PFCR' */
    bne sd_close_ret
    movhu (4,a2),d0
    cmp 1,d0                            /* version == 1 */
    bne sd_close_ret
    movhu (6,a2),d0
    cmp 64,d0                           /* hdr_len == 64 */
    bne sd_close_ret
    movhu (8,a2),d0
    cmp 112,d0                          /* rec_len == 112 */
    bne sd_close_ret
    movbu (10,a2),d0
    cmp 29,d0                           /* color_count <= 29 */
    bhi sd_close_ret
    movbu (11,a2),d1
    cmp 10,d1                           /* bw_count <= 10 */
    bhi sd_close_ret
    or d1,d0
    cmp 0,d0                            /* require at least 1 color or B&W look */
    beq sd_close_ret

    movhu (20,a2),d2                    /* total_recs (1..39) */
    cmp 1,d2
    bcs sd_close_ret
    cmp 39,d2
    bhi sd_close_ret

    /* payload_bytes = total_recs * 112 = (d2 << 6) + (d2 << 5) + (d2 << 4) */
    mov d2,d0
    mov d2,d1
    mov d2,d3
    asl 6,d0
    asl 5,d1
    asl 4,d3
    add d1,d0
    add d3,d0
    mov (12,a2),d1
    cmp d0,d1
    bne sd_close_ret
    mov d0,d2                           /* d2 = expected payload bytes */

    /* 5. Read all PFCR records directly into P + 64 */
    mov a2,a0
    add 64,a0
    mov 1,d0
    mov d2,d1
    mov (8,sp),a1
    call stock_fread,[d2,d3,a2,a3],24
    mov d0,d3

    mov (8,sp),a0
    call stock_fclose,[d2,a2,a3],16
    clr d0
    mov d0,(8,sp)

    cmp d2,d3
    bne sd_free_ret

    /* Publish shifted Class-2 handle ((P - pool2_base) >> 6) + 1 */
    mov (4,sp),d0
    mov pool2_base,d1
    sub d1,d0
    lsr 6,d0
    add 1,d0
    movhu d0,(bss_state_handle)
    bra sd_ret

sd_close_ret:
    mov (8,sp),a0
    cmp 0,a0
    beq sd_free_ret
    call stock_fclose,[d2,a2,a3],16
sd_free_ret:
    mov (4,sp),a0
    cmp 0,a0
    beq sd_ret
    call stock_free,[],4
sd_ret:
    ret [d2,d3,a2,a3],44

/* ==================== 5. SEC 8 CRT SLOT LOOKUP + PIXEL FX ==================== */

.section .cad_code,"ax"
.global get_crt_slot_hv, get_crt_slot_live, mix_apply, curve_apply, wl_apply, grain_mod

/* get_crt_slot_hv(d0 = req_mask, d1 = hue (0..29), d2 = vivid_s8 (-4..+3)) -> a0 = rec ptr or 0 */
.balign 4
get_crt_slot_hv:
    mov d0,d3                           /* d3 = req_mask */
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi gcs_null
    asl 6,d0
    mov pool2_base,a3
    add d0,a3
    mov (a3),d0
    cmp 0x52434650,d0                   /* 'PFCR' */
    bne gcs_null

    /* d1 = Hue (must be 1..29; Hue 0 = stock Color Creator!) */
    exthu d1
    cmp 1,d1
    bcs gcs_null
    cmp 29,d1
    bhi gcs_null

    /* d2 = Vivid (s8); Vivid == -4 maps to B&W slots 29..29+bw_count-1 */
    extb d2
    cmp -4,d2
    bne gcs_color_slot

    movbu (11,a3),d0                    /* bw_count */
    cmp d0,d1
    bhi gcs_null
    add 28,d1                           /* idx = 29 + (hue - 1) */
    bra gcs_chk_tot

gcs_color_slot:
    movbu (10,a3),d0                    /* color_count */
    cmp d0,d1
    bhi gcs_null
    add -1,d1                           /* idx = hue - 1 */

gcs_chk_tot:
    movhu (20,a3),d0                    /* total_recs */
    cmp d0,d1
    bcc gcs_null

    /* off = 64 + idx*112 = 64 + (idx<<6) + (idx<<5) + (idx<<4) */
    mov d1,d0
    mov d1,d2
    asl 6,d0
    asl 5,d1
    asl 4,d2
    add d1,d0
    add d2,d0
    add 64,d0
    mov a3,a0
    add d0,a0

    movbu (a0),d0                       /* rec.flags */
    btst 128,d0                         /* bit 7 = active/valid */
    beq gcs_null
    cmp 0,d3
    beq gcs_ret_ok
    and d3,d0
    beq gcs_null
gcs_ret_ok:
    ret [d2,d3,a2,a3],20
gcs_null:
    mov 0,a0
    ret [d2,d3,a2,a3],20

/* get_crt_slot_live(d0 = req_mask) -> queries live_get(617) Hue & live_get(618) Vivid -> a0 */
.balign 4
get_crt_slot_live:
    mov d0,d3                           /* save req_mask */
    mov 617,d0
    call stock_live_get,[],4
    mov d0,d2                           /* temp hue */
    mov 618,d0
    call stock_live_get,[],4
    mov d2,d1                           /* hue */
    mov d0,d2                           /* vivid */
    mov d3,d0                           /* req_mask */
    call get_crt_slot_hv,[d2,d3,a2,a3],20
    ret [d2,d3,a2,a3],20

.balign 4
mix_apply:
    add -32,sp
    mov a2,(24,sp)
    mov a3,(28,sp)

    mov 1,d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq mix_miss

    mov a0,a1
    add 8,a1                            /* PFCR mat[9] at rec+8 */
    mov sp,a0
    add 4,a0
    mov (24,sp),d0
    call stock_matrix_mul,[d2,d3,a2,a3],116

    mov d2,a0
    mov sp,a1
    add 4,a1
    call stock_matrix_pack,[d2,a2,a3],12

    mov (24,sp),a2
    mov (28,sp),a3
    add 32,sp
    jmp mix_hook_resume

mix_miss:
    mov (24,sp),a2
    mov (28,sp),a3
    add 32,sp
    mov d2,a0
    mov a2,a1
    call stock_matrix_pack,[d2,a2,a3],12
    jmp mix_hook_resume

.balign 4
curve_apply:
    add -16,sp
    mov d0,(4,sp)
    mov a2,(8,sp)
    mov a3,(12,sp)

    mov 2,d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq curve_done

    movbu (1,a0),d0                     /* PFCR curve_id at rec+1 */
    add -1,d0
    cmp 7,d0
    bcc curve_done
    asl2 d0
    mov curve_rows,a3
    add d0,a3
    mov (a3),a3

    mov (68,sp),a2
    mov a2,a0
    call stock_gamma_var,[],0
    extbu d0
    movhu (14,a2),d1
    mov a3,a0
    call stock_gamma_pick,[d2,d3],8

    mov a0,(80,sp)
    mov a0,(84,sp)
    mov a0,(88,sp)

curve_done:
    mov (4,sp),d0
    mov (8,sp),a2
    mov (12,sp),a3
    add 16,sp
    jmp curve_hook_resume

.balign 4
wl_apply:
    mov (8,sp),a0
    movhu (16,a0),d0
    mov 4080,d1
    and d0,d1
    bne wl_miss
    and 15,d0
    cmp 1,d0
    bhi wl_miss

    mov 48,d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq wl_miss
    mov a0,a1

    movbu (a1),d0
    btst 32,d0
    beq wl_chk_grain
    mov (4,sp),a0
    mov (a0),d0
    or 128,d0
    mov d0,(a0)

wl_chk_grain:
    movbu (a1),d0
    btst 16,d0
    beq wl_miss

    mov wl_dev_post,a2
    mov d2,d0
    exthu d0
    mov d0,d1
    asl 3,d0
    asl2 d1
    add d1,d0
    mov a3,a0
    add d0,a0
    mov wl_dev_entry,d0
    mov d0,(a0)
    mov grain_mod,d0
    mov d0,(4,a0)
    jmp wl_after_grain

wl_miss:
    jmp wl_default_path

.balign 4
grain_mod:
    movbu (16,a1),d0
    cmp 0,d0
    bne gm_ret_fast
    add -16,sp
    mov mdr,d0
    mov d0,(4,sp)
    mov a1,(8,sp)
    mov 16,d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq gm_restore
    movbu (4,a0),d0                     /* PFCR grain at rec+4 */
    add -1,d0
    cmp 3,d0
    bcc gm_restore
    add 1,d0
    mov (8,sp),a1
    movbu d0,(1088,a1)
    mov 2306,d0
    movhu d0,(12,a1)
gm_restore:
    mov (4,sp),d0
    mov d0,mdr
    add 16,sp
gm_ret_fast:
    clr d0
    retf [],0

/* ==================== 5b. SPLIT TONING + COMBINER 11 (STILL IN SEC 8) ==================== */

.section .cad_fx,"ax"
.global split_apply, c11_apply

umul10:
    clr d2
    mov d0,d3
umul_lp:
    cmp 0,d1
    beq umul_dn
    btst 1,d1
    beq umul_sk
    add d3,d2
umul_sk:
    add d3,d3
    lsr 1,d1
    bra umul_lp
umul_dn:
    mov d2,d0
    ret [d2,d3],8

smul10:
    cmp 0,d0
    bge smul_pos
    mov d0,d2
    clr d0
    sub d2,d0
    call umul10,[d2,d3],8
    mov d0,d2
    clr d0
    sub d2,d0
    ret [d2,d3],12
smul_pos:
    call umul10,[d2,d3],8
    ret [d2,d3],12

decode_split_k:
    mov d0,d2
    and 15,d2
    asl 24,d0
    asr 28,d0
    cmp 12,d2
    bcc dsk_zero
    cmp 0,d0
    beq dsk_zero
    cmp -5,d0
    blt dsk_zero
    cmp 5,d0
    bgt dsk_zero
    mov d0,d3
    mov d2,d0
    add d2,d0
    add d2,d0
    mov st_k,a2
    add d0,a2
    clr d2
dsk_ch:
    movbu (a2),d0
    extb d0
    cmp 0,d3
    bge dsk_pos_str
    mov d0,d1
    clr d0
    sub d1,d0
    clr d1
    sub d3,d1
    bra dsk_mul
dsk_pos_str:
    mov d3,d1
dsk_mul:
    call smul10,[d2,d3],12
    mov d0,(a1)
    inc a2
    inc4 a1
    inc d2
    cmp 3,d2
    blt dsk_ch
    ret [d2,d3,a2,a3],20
dsk_zero:
    clr d0
    mov d0,(a1)
    mov d0,(4,a1)
    mov d0,(8,a1)
    ret [d2,d3,a2,a3],20

bend_ch:
    mov d1,(4,sp)
    asl2 d0
    mov d0,(8,sp)
    mov a2,a0
    add d0,a0
    mov (4,a0),d0
    mov (56,a2),d1
    call smul10,[d2,d3],12
    mov d0,d2
    mov (8,sp),d0
    mov a2,a0
    add d0,a0
    mov (16,a0),d0
    mov (60,a2),d1
    call smul10,[d2,d3],12
    add d2,d0
    asr 8,d0
    mov (4,sp),d1
    add d1,d0
    cmp 0,d0
    bge bc_lo
    clr d0
bc_lo:
    cmp 1023,d0
    ble bc_hi
    mov 1023,d0
bc_hi:
    mov (8,sp),d1
    mov a2,a0
    add d1,a0
    mov (28,a0),d1
    cmp d1,d0
    bge bc_mx
    mov d1,d0
bc_mx:
    mov d0,(28,a0)
    ret [d2,d3,a2,a3],28

.balign 4
split_apply:
    add -64,sp
    mov d2,(40,sp)
    mov d3,(44,sp)
    mov a2,(48,sp)
    mov a3,(52,sp)

    mov 4,d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq sp_done
    mov a0,a3

    movbu (2,a3),d0                     /* PFCR split_sh at rec+2 */
    mov sp,a1
    add 4,a1
    call decode_split_k,[d2,d3,a2,a3],20
    movbu (3,a3),d0                     /* PFCR split_hl at rec+3 */
    mov sp,a1
    add 16,a1
    call decode_split_k,[d2,d3,a2,a3],20

    mov (4,sp),d0
    mov (8,sp),d1
    or d1,d0
    mov (12,sp),d1
    or d1,d0
    mov (16,sp),d1
    or d1,d0
    mov (20,sp),d1
    or d1,d0
    mov (24,sp),d1
    or d1,d0
    cmp 0,d0
    beq sp_done

    mov (92,sp),a2
    mov (1052,a2),a3
    cmp 0,a3
    bne sp_buf_ok
    mov (1056,a2),a3
    cmp 0,a3
    beq sp_done

sp_buf_ok:
    clr d0
    mov d0,(28,sp)
    mov d0,(32,sp)
    mov d0,(36,sp)

    clr d2
sp_loop:
    mov (a3),d3
    mov d3,d0
    lsr 10,d0
    and 1023,d0
    mov 1023,d1
    sub d0,d1
    mov d0,a2
    mov d1,a1
    call umul10,[d2,d3],8
    lsr 10,d0
    mov d0,a0
    mov a1,d1
    call umul10,[d2,d3],8
    lsr 10,d0
    mov d0,(56,sp)
    mov a0,d0
    mov a2,d1
    call umul10,[d2,d3],8
    lsr 10,d0
    mov d0,(60,sp)

    mov sp,a2
    clr d0
    mov d3,d1
    and 1023,d1
    call bend_ch,[d2,d3,a2,a3],28
    mov d0,a1
    mov 1,d0
    mov d3,d1
    lsr 10,d1
    and 1023,d1
    call bend_ch,[d2,d3,a2,a3],28
    asl 10,d0
    mov a1,d1
    or d0,d1
    mov d1,a1
    mov 2,d0
    mov d3,d1
    lsr 20,d1
    and 1023,d1
    call bend_ch,[d2,d3,a2,a3],28
    asl 20,d0
    mov a1,d1
    or d0,d1
    mov d1,(a3)

    inc4 a3
    inc d2
    cmp 256,d2
    blt sp_loop

sp_done:
    mov (40,sp),d2
    mov (44,sp),d3
    mov (48,sp),a2
    mov (52,sp),a3
    add 64,sp
    jmp split_hook_resume

.balign 4
c11_apply:
    mov 32,d0
    call get_crt_slot_live,[d2,d3,a2,a3],20
    cmp 0,a0
    beq c11_stock
    mov a0,a1

    movbu (5,a1),d0                     /* PFCR effect_type at rec+5 */
    movbu (6,a1),d1                     /* PFCR effect_str  at rec+6 */
    add -1,d1
    cmp 5,d1
    bcc c11_stock
    add d1,d1

    cmp 3,d0
    beq c11_clarity
    cmp 1,d0
    beq c11_bloom_w
    cmp 2,d0
    bne c11_stock
c11_bloom_w:
    mov bloom_w,a0
    add d1,a0
    movhu (a0),d3
    bra c11_have_w
c11_clarity:
    mov clarity_w,a0
    add d1,a0
    movhu (a0),d3

c11_have_w:
    movbu (7,a1),d1                     /* PFCR effect_tint at rec+7 */
    cmp 2,d0
    bne c11_tint_set
    cmp 0,d1
    bne c11_tint_set
    mov 1,d1
c11_tint_set:
    mov d1,d2
    cmp 3,d0
    bne c11_setup
    clr d2

c11_setup:
    mov (8,a2),d0
    mov 6056,a2
    add d0,a2
    mov a2,a0
    call stock_c11_init,[d2,d3],8
    mov 0x0eee2001,d0
    mov d0,(4,a2)
    mov 0x002a0000,d0
    mov d0,(64,a2)
    mov d0,(108,a2)

    mov d3,(72,a2)
    mov 1024,d0
    sub d3,d0
    mov d0,a3

    cmp 0,d2
    bne c11_tinted
    mov d3,d1
    exthu d1
    mov d1,d0
    asl 16,d0
    or d1,d0
    mov d0,(68,a2)
    mov a3,d1
    exthu d1
    mov d1,d0
    asl 16,d0
    or d1,d0
    mov d0,(112,a2)
    mov a3,d0
    jmp stock_c11_tail

c11_tinted:
    add -1,d2
    cmp 4,d2
    bcc c11_stock_tail
    add d2,d2
    mov tint_k,a1
    add d2,a1
    movbu (a1),d0
    mov a3,d1
    call umul10,[d2,d3],8
    lsr 3,d0
    cmp 1024,d0
    bls c11_cb_ok
    mov 1024,d0
c11_cb_ok:
    mov d0,d2
    movbu (1,a1),d0
    mov a3,d1
    call umul10,[d2,d3],8
    lsr 3,d0
    cmp 1024,d0
    bls c11_cr_ok
    mov 1024,d0
c11_cr_ok:
    mov d0,d3
    asl 16,d0
    or d2,d0
    mov d0,(112,a2)
    mov 1024,d0
    sub d3,d0
    exthu d0
    asl 16,d0
    mov 1024,d1
    sub d2,d1
    exthu d1
    or d1,d0
    mov d0,(68,a2)
    mov a3,d0
    jmp stock_c11_tail

c11_stock_tail:
    mov a3,d0
    jmp stock_c11_tail
c11_stock:
    jmp stock_c11_crt

/* crt_wb_shift_gains(a0 = rec, a1 = fbcc8_sp):
 * Applies per-preset s8 wb_a (rec+62) and wb_g (rec+63) to R (52,sp) and B (54,sp)
 * inside 0x604fbcc8 using wb_mul_q8[7 +/- delta] and umul10 (zero mul/setlb opcodes).
 */
.balign 4
.global crt_wb_shift_gains
crt_wb_shift_gains:
    movbu (62,a0),d2                    /* wb_a (-7..+7) */
    extb d2
    movbu (63,a0),d3                    /* wb_g (-7..+7) */
    extb d3
    mov d2,d0
    or d3,d0
    cmp 0,d0
    beq cws_ret

    cmp -7,d2
    bge cws_wa_hi
    mov -7,d2
cws_wa_hi:
    cmp 7,d2
    ble cws_wg_lo
    mov 7,d2
cws_wg_lo:
    cmp -7,d3
    bge cws_wg_hi
    mov -7,d3
cws_wg_hi:
    cmp 7,d3
    ble cws_calc
    mov 7,d3

cws_calc:
    mov a1,a2                           /* a2 = fbcc8_sp */
    mov wb_mul_q8,a3                    /* a3 = wb_mul_q8 */

    /* R gain (52,a2) *= mul_q8(7 + wb_a) * mul_q8(7 - wb_g) */
    movhu (52,a2),d0
    mov 7,d1
    add d2,d1
    add d1,d1
    movhu (d1,a3),d1
    call mul_u16_q8,[d2,d3],12
    mov 7,d1
    sub d3,d1
    add d1,d1
    movhu (d1,a3),d1
    call mul_u16_q8,[d2,d3],12
    movhu d0,(52,a2)

    /* B gain (54,a2) *= mul_q8(7 - wb_a) * mul_q8(7 - wb_g) */
    movhu (54,a2),d0
    mov 7,d1
    sub d2,d1
    add d1,d1
    movhu (d1,a3),d1
    call mul_u16_q8,[d2,d3],12
    mov 7,d1
    sub d3,d1
    add d1,d1
    movhu (d1,a3),d1
    call mul_u16_q8,[d2,d3],12
    movhu d0,(54,a2)

    mov 1,d0
    movbu d0,(41,a2)
cws_ret:
    ret [d2,d3,a2,a3],20

mul_u16_q8:
    call umul10,[d2,d3],8
    add 128,d0
    lsr 8,d0
    cmp 1,d0
    bcc muq_hi
    mov 1,d0
muq_hi:
    cmp 65535,d0
    bls muq_ret
    mov 65535,d0
muq_ret:
    ret [d2,d3],12

/* ==================== 6. LIVE-VIEW FOCUS DISTANCE BAR + DEPTH OF FIELD ==================== */
.include "hud_dof_penf.inc"

/* Keep .sec4_crt_ui data tables at the very end so objdump code audit covers all code above! */
.section .sec4_crt_ui,"ax"
.balign 2
hue_lut:
    .hword 7000,6000,5000,4000,3000,2000,1000,0,-1000,-2000,-3000,-4000,-5000,-6000,-7000
lightness_lut:
    .hword -300,-250,-200,-150,-100,-50,-25,0,25,50,100,150,200,250,300
