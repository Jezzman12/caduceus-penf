/* Caduceus for Olympus PEN-F (v0.3.1-alpha)
 * Based on Caduceus for the Olympus PEN E-P7 by cakelesscoder (Apache-2.0)
 * and split-toning formula / st_k from Caduceus for OM-3 by androidfanman (Apache-2.0).
 * Target: Olympus PEN-F 3.1 build 3101 (layered on PEN-F HSL alpha-20261017).
 *
 * Features driven by C:\PENFMOD\LOOKS.BIN (Caduceus v3/v4 format) on COLOR 1..3:
 *   1. 3x3 Colour Mix (hardware Q7xQ8 matmul, row sums = 128)
 *   2. Base Curve (7 hardware gamma rows: standard/auto/pale/light/pop/flat/log)
 *   3. Split Toning (12-colour Shadows & Highlights, in-place 10-bit RGB gamma bend)
 *   4. Per-Profile WB Fine-Tune (A-B / G-M -7..+7 across all 14 pipeline sites, off in CWB)
 *   5. Hardware Film Grain (single-pass combiner 32, strength 1..3)
 *   6. Hardware Bloom, Clarity & Tinted Halation (Soft Focus 0x80 + Combiner 11 weights)
 *
 * Hard safety invariants:
 * - ZERO runtime writes into flash-loaded firmware image RAM.
 * - No mul/div/setlb/udf/break/0xfb instructions.
 * - Boot-safe: every trampoline checks (sec_loaded_mask) == 0xFF and valid handle
 *   at bss_state_handle (0xa1c58406) before branching into Sec 8.
 * - Full HLS_EVENT task-ID + SD MOUNT OK (0xF000) gate before calling malloc/fopen.
 */

/* ==================== 1. HOOK SITES ==================== */

.section .sd_hook,"ax"
    jmp sd_trampoline

.section .mix_hook,"ax"
    jmp mix_trampoline

.section .curve_hook,"ax"
    jmp curve_trampoline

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

.section .c11_jtbl,"a"
    .long c11_trampoline

.section .wl_fast_jtbl,"a"
    .long wl_fast_trampoline

.section .exif_hook,"ax"
    call exif_tramp,[d2,d3],12

.section .sdk_api_kill,"a"
    .long kh_ret0

.section .key_hook,"ax"
    jmp bank_key_hook
    nop
    nop

.section .str_hook,"ax"
    jmp str_name_hook
    .rept 17
    nop
    .endr

/* ==================== 2. TRAMPOLINES (SEC 1..3 FF GAPS ONLY!) ==================== */

.section .curve_tramp,"ax"
.global curve_trampoline
curve_trampoline:
    call stock_gamma_select,[d2,d3,a2,a3],28
    mov (56,sp),a0
    mov (48,a0),d1
    cmp 11,d1
    bne curve_tramp_ret
    movbu (sec_loaded_mask),d1
    cmp 0xff,d1
    bne curve_tramp_ret
    movhu (bss_state_handle),d1
    add -1,d1
    cmp pool1_max_off,d1
    bhi curve_tramp_ret
    jmp curve_apply
curve_tramp_ret:
    jmp curve_hook_resume

.section .sd_trampoline,"ax"
.global sd_trampoline
sd_trampoline:
.ifdef DIAG_MODE
    mov d0,d1
    and 0xff00ffff,d1
    cmp 0x02000100,d1
    beq sd_tramp_trig
    cmp 0x02000004,d0
    bne sd_tramp_stock
sd_tramp_trig:
    movbu (sec_loaded_mask),d1
    and 0xa0,d1
    cmp 0xa0,d1
    bne sd_tramp_stock
    movhu (bss_state_handle),d1
    cmp 0,d1
    bne sd_tramp_stock
    call sd_load_looks,[d2,d3,a2,a3],124
    mov (52,sp),d0
sd_tramp_stock:
    call stock_event_filter,[],4
    jmp sd_hook_resume
.else
    cmp 0x02000100,d0
    bne sd_tramp_stock
    mov (sec_loaded_mask),d1
    cmp 0xff,d1
    bne sd_tramp_stock
    call sd_load_looks,[d2,d3,a2,a3],44
    mov (52,sp),d0
sd_tramp_stock:
    call stock_event_filter,[],4
    jmp sd_hook_resume
.endif

.section .exif_tramp,"ax"
.global exif_tramp
exif_tramp:
    /* Preserve d0,d1,a0,a1; d2/d3 already saved by caller's `call ..., [d2,d3], 12`! */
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
    cmp 11,d3
    bne mix_tramp_stock
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne mix_tramp_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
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
    cmp 11,d0
    bne split_tramp_ret
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne split_tramp_ret
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi split_tramp_ret
    jmp split_apply
split_tramp_ret:
    jmp split_hook_resume

.section .wl_tramp,"ax"
.global wl_trampoline
wl_trampoline:
    cmp 12,d1
    bcc wl_to_hash
    cmp 11,d1
    bne wl_to_def
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne wl_to_def
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi wl_to_def
    jmp wl_apply
wl_to_hash:
    jmp wl_hash_dispatch
wl_to_def:
    jmp wl_default_path

.section .csel_tramp,"ax"
.global csel_trampoline, wl_fast_trampoline
csel_trampoline:
    cmp 12,d0
    beq csel_to_mono
    cmp 11,d0
    bne csel_to_next
    mov (a2),a0
    movhu (12,a0),d0
    cmp 2306,d0
    beq csel_to_32
    mov 11,d0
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

.section .wb_c11_tramp,"ax"
.global wb_trampoline, c11_trampoline
wb_trampoline:
    /* Caller uses `call ...,[d2,d3],12`, so d2 is already saved; d0,d1,a0 preserved! */
    movbu (sec_loaded_mask),d2
    cmp 0xff,d2
    bne wb_tramp_stock
    movhu (bss_state_handle),d2
    add -1,d2
    cmp pool1_max_off,d2
    bhi wb_tramp_stock
    jmp wb_get
wb_tramp_stock:
    jmp stock_prop_get

c11_trampoline:
    mov (48,a2),d0
    cmp 11,d0
    bne c11_to_stock
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne c11_to_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi c11_to_stock
    jmp c11_apply
c11_to_stock:
    jmp stock_c11_handler

/* ==================== 3. SEC 6 WB STUB + TABLES ==================== */

.section .wb_stub,"ax"
.global wb_get
wb_get:
    mov d0,d2
    mov d1,d3
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne wb_pass
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi wb_pass
    btst 3,d0
    bne wb_pass
    mov pool1_base,a1
    add d0,a1
    mov (a1),d0
    cmp 0x32564443,d0                   /* 'CDV2' */
    bne wb_pass
    movbu (4,a1),d0
    btst 8,d0
    beq wb_pass

    mov 0x8121,d0                       /* WB category != 3 (CWB) */
    clr d1
    mov 0,a0
    call stock_prop_get,[d2,d3],12
    cmp 3,d0
    beq wb_pass

    mov 0x9481,d0                       /* Picture Mode == 11 (COLOR) */
    clr d1
    mov 0,a0
    call stock_prop_get,[d2,d3],12
    cmp 11,d0
    bne wb_pass

    mov 0xf6b1,d0                       /* Active COLOR profile 1..3 */
    clr d1
    mov 0,a0
    call stock_prop_get,[d2,d3],12
    add -1,d0
    cmp 3,d0
    bcc wb_pass

    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    add 16,d0
    movhu (bss_state_handle),d1
    add -1,d1
    mov pool1_base,a0
    add d1,a0
    add d0,a0
    movbu (a0),d0
    btst 8,d0                           /* bit 3 = WB valid */
    beq wb_pass

    cmp 0x84f9,d2
    beq wb_ret_ab
    cmp 0x9679,d2
    bne wb_pass
    movbu (3,a0),d0
    bra wb_ret_val
wb_ret_ab:
    movbu (2,a0),d0
wb_ret_val:
    extb d0
    mov d3,d1
    ret [d2,d3],12

wb_pass:
    mov d2,d0
    mov d3,d1
    mov 0,a0
    jmp stock_prop_get

.section .wl_fast_code,"ax"
.global wl_fast_check
.balign 4
wl_fast_check:
    /* STILL-ONLY gate at 0x604c4b3f for COLOR (mode 11): d1 = *(u16*)(JOB+20).
     * Preserve MDR & sp because 0x604c4c08 returns via retf [d2,d3,a2,a3],20.
     * Only bypass fast-path when (job_type & 0x0ff0) == 0, (job_type & 0xf) <= 1,
     * AND active COLOR slot enables Grain (16) or Bloom/Halation/Clarity (32).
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
    call get_color_slot,[d2,d3,a2,a3],20
    mov (4,sp),d0
    mov d0,mdr
    add 8,sp
    cmp 0,a0
    beq wl_fc_ret1
    jmp wl_fast_bypass
wl_fc_ret1:
    jmp wl_fast_return1

.section .cad_tables,"a"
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
.ifdef DIAG_MODE
str_diag_path:
    .asciz "C:\\PENFMOD\\DIAG.BIN"
str_mode_w:
    .asciz "w"
.endif

/* ==================== 4. SEC 4 v0.4 CODE (BANK SWITCHER + NAMING + EXIF) ==================== */

.section .sec4_v04,"ax"
.global kh_ret0, bank_activate, str_name_hook, bank_key_hook, exif_get

kh_ret0:
    clr d0
    rets

/* bank_activate: a2 = P, d0 = bank_idx (0..num_banks-1). Preserves d2/d3/a2/a3 via frame. */
.balign 4
bank_activate:
    movbu (7,a2),d1                     /* num_banks */
    cmp d1,d0
    bcs ba_idx_ok
    clr d0
ba_idx_ok:
    movbu d0,(8,a2)                     /* active_bank */

    /* Copy 3 x 48 = 144 B (36 dwords) from P + 448 + bank_idx*144 -> P + 16 */
    mov d0,d1
    asl 7,d0
    asl 4,d1
    add d1,d0                           /* 144 * bank_idx */
    mov a2,a0
    add 448,a0
    add d0,a0
    mov a2,a1
    add 16,a1
    mov 36,d1
ba_copy_slots:
    mov (a0),d0
    mov d0,(a1)
    inc4 a0
    inc4 a1
    add -1,d1
    bne ba_copy_slots

    /* Compute active valid_mask (P+4) & name_mask (P+5) */
    clr d2
    clr d3
    mov 1,d1                            /* bit 1, 2, 4 */
    mov a2,a0
    add 16,a0
ba_mask_loop:
    movbu (a0),d0
    or d0,d2
    movbu (32,a0),d0
    cmp 0,d0
    beq ba_mask_noname
    or d1,d3
ba_mask_noname:
    add d1,d1
    add 48,a0
    cmp 8,d1
    bne ba_mask_loop
    movbu d2,(4,a2)
    movbu d3,(5,a2)

    /* Build 6 NUL-terminated UTF-16LE labels at P + 160 + idx*48 (idx = 0..5) */
    clr d3
ba_lbl_loop:
    mov d3,d0
    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    mov a2,a1
    add 160,a1
    add d0,a1                           /* a1 = dst UTF-16LE buffer */

    mov d3,d2                           /* d2 = slot 0..2 */
    cmp 3,d2
    bcs ba_chk_bank_pfx
    add -3,d2
    mov 64,d0                           /* '@' */
    movhu d0,(a1)
    add 2,a1
    mov 65,d0                           /* 'A' */
    movhu d0,(a1)
    add 2,a1
    mov 48,d0                           /* '0' */
    movhu d0,(a1)
    add 2,a1
    mov 66,d0                           /* 'B' */
    movhu d0,(a1)
    add 2,a1
    mov 50,d0                           /* '2' + slot -> '2'/'3'/'4' */
    add d2,d0
    movhu d0,(a1)
    add 2,a1
    mov 64,d0                           /* '@' */
    movhu d0,(a1)
    add 2,a1

ba_chk_bank_pfx:
    movbu (7,a2),d0
    cmp 1,d0
    bls ba_copy_name
    mov 66,d0                           /* 'B' */
    movhu d0,(a1)
    add 2,a1
    movbu (8,a2),d0
    add 1,d0                            /* bank_num = 1..10 */
    cmp 10,d0
    bcs ba_one_digit
    mov 49,d1                           /* '1' */
    movhu d1,(a1)
    add 2,a1
    add -10,d0
ba_one_digit:
    add 48,d0                           /* '0'..'9' */
    movhu d0,(a1)
    add 2,a1
    mov 58,d0                           /* ':' */
    movhu d0,(a1)
    add 2,a1

ba_copy_name:
    mov d2,d0
    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    add 48,d0                           /* 16 + slot*48 + 32 */
    mov a2,a0
    add d0,a0
ba_wcp:
    movbu (a0),d0
    movhu d0,(a1)
    inc a0
    add 2,a1
    cmp 0,d0
    bne ba_wcp

    inc d3
    cmp 6,d3
    bcs ba_lbl_loop
    ret [d2,d3,a2,a3],20

/* str_name_hook: at 0x60bcb228 (callers use `call ...,[d2],8`, d0 = u16 string_id -> a0 = UTF-16LE ptr). */
.balign 4
str_name_hook:
    mov d0,d2
    exthu d2

    mov d2,d0
    mov 2749,d1
    sub d1,d0
    cmp 6,d0                            /* 2749..2754 -> idx 0..5 */
    bcs sn_matched

    mov d2,d0
    mov 2859,d1
    sub d1,d0
    cmp 3,d0                            /* 2859..2861 -> idx 0..2 */
    bcc str_stock

sn_matched:
    mov d0,a1                           /* save idx 0..5 in a1 */
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne str_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi str_stock
    btst 3,d0
    bne str_stock
    mov pool1_base,a0
    add d0,a0
    mov (a0),d0
    cmp 0x32564443,d0                   /* 'CDV2' */
    bne str_stock

    mov a1,d0
    cmp 3,d0
    bcs sn_slot_ok
    add -3,d0
sn_slot_ok:
    mov 1,d1
    cmp 0,d0
    beq sn_chk_nm
    mov 2,d1
    cmp 1,d0
    beq sn_chk_nm
    mov 4,d1
sn_chk_nm:
    movbu (5,a0),d0                     /* name_mask */
    and d1,d0
    beq str_stock

    mov a1,d0
    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    add 160,d0
    add d0,a0                           /* a0 = P + 160 + idx*48 */
    ret [d2],8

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

/* bank_key_hook: at 0x60bb0824 (entered via `call 0x60bb0824,[d2,d3,a2,a3],36`).
 * Intercepts OLY_PRESS_DEL_KEY (+1) & OLY_LONG_PRESS_DEL_KEY (-1) ONLY from
 * ShootingCommon STATE EXECUTE (return PC = 0x60bb3832), never Playback/Menus.
 */
.balign 4
bank_key_hook:
    mov mdr,d2
    cmp 0x60bb3832,d2
    bne bank_key_pass
    cmp 0x01000026,d0                   /* OLY_PRESS_DEL_KEY */
    beq bank_key_next
    cmp 0x01000028,d0                   /* OLY_LONG_PRESS_DEL_KEY */
    bne bank_key_pass
    mov -1,d2
    bra bank_key_do
bank_key_next:
    mov 1,d2
bank_key_do:
    add -24,sp
    mov d0,(4,sp)
    mov d1,(8,sp)
    mov a0,(12,sp)
    mov a1,(16,sp)
    mov mdr,d0
    mov d0,(20,sp)
    mov d2,d0
    call bank_try_switch,[d2,d3,a2,a3],20
    cmp 1,d0
    bne bank_key_restore
    mov (20,sp),d0
    mov d0,mdr
    add 24,sp
    mov 1,d0                            /* consumed */
    ret [d2,d3,a2,a3],36
bank_key_restore:
    mov (20,sp),d0
    mov d0,mdr
    mov (4,sp),d0
    mov (8,sp),d1
    mov (12,sp),a0
    mov (16,sp),a1
    add 24,sp
bank_key_pass:
    mov a0,(4,sp)
    mov 0,a3
    mov a3,a2
    clr d3
    cmp d3,d1
    jmp key_disp_resume

/* bank_try_switch: d0 = delta (+1 or -1) -> d0 = 1 if switched, else 0. */
bank_try_switch:
    mov d0,d3
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne bts_fail
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi bts_fail
    btst 3,d0
    bne bts_fail
    mov pool1_base,a2
    add d0,a2
    mov (a2),d0
    cmp 0x32564443,d0                   /* 'CDV2' */
    bne bts_fail
    movbu (7,a2),d2                     /* num_banks */
    cmp 1,d2
    bls bts_fail

    mov 111,d0                          /* picture mode == 11 (COLOR) */
    call stock_live_get,[],4
    cmp 11,d0
    bne bts_fail

    movbu (8,a2),d0                     /* active_bank */
    add d3,d0
    cmp 0,d0
    bge bts_chk_hi
    add d2,d0
    bra bts_apply
bts_chk_hi:
    cmp d2,d0
    bcs bts_apply
    sub d2,d0
bts_apply:
    call bank_activate,[d2,d3,a2,a3],20
    mov 1,d0
    ret [d2,d3,a2,a3],20
bts_fail:
    clr d0
    ret [d2,d3,a2,a3],20

/* exif_get: reached from exif_tramp on capture setup `0x6054edef` (`key = 0x5ef1`). */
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

/* exif_fill: a0 = cap -> writes ImageDescription (cap+1448) & UserComment (cap+2196) if named COLOR preset active. */
exif_fill:
    mov a0,d2                           /* d2 = cap */
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne ef_done
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi ef_done
    btst 3,d0
    bne ef_done
    mov pool1_base,a2
    add d0,a2
    mov (a2),d0
    cmp 0x32564443,d0                   /* 'CDV2' */
    bne ef_done

    mov 111,d0                          /* picture mode == 11 (COLOR) */
    call stock_live_get,[],4
    cmp 11,d0
    bne ef_done

    mov 912,d0                          /* COLOR slot 1..3 */
    call stock_live_get,[],4
    add -1,d0
    cmp 3,d0
    bcc ef_done

    mov 1,d1
    cmp 0,d0
    beq ef_chk_nm
    mov 2,d1
    cmp 1,d0
    beq ef_chk_nm
    mov 4,d1
ef_chk_nm:
    movbu (5,a2),d3                     /* name_mask */
    and d1,d3
    beq ef_done

    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    add 48,d0                           /* 16 + slot*48 + 32 */
    mov a2,a3
    add d0,a3                           /* a3 = ASCII name */
    movbu (a3),d0
    cmp 0,d0
    beq ef_done

    /* ImageDescription (cap+1448, 32 B, NUL-padded) */
    mov d2,a0
    add 1448,a0
    mov a3,a1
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

/* ==================== 4b. SEC 4v04b SD LOADER (UP TO 30 PRESETS / 10 BANKS) ==================== */

.section .sec4_v04b,"ax"
.global sd_load_looks

sd_load_looks:
.ifdef DIAG_MODE
    /* Save triggering event & zero diag[0..15] at (40..103,sp) */
    mov d0,(36,sp)
    mov sp,a0
    add 40,a0
    clr d0
    mov 16,d1
sd_diag_zero:
    mov d0,(a0)
    inc4 a0
    add -1,d1
    bne sd_diag_zero

    mov 0x47414944,d0                   /* 'DIAG' */
    mov d0,(40,sp)
    mov (36,sp),d0                      /* triggering event code */
    mov d0,(44,sp)
    mov (sec_loaded_mask),d0            /* byte0=sec_mask, upper u16=init_handle */
    mov d0,(48,sp)

    mov (event_mgr_ptr),a2
    mov a2,(52,sp)                      /* diag[3] = event_mgr_ptr */
    clr d2
    cmp 0,a2
    beq sd_diag_no_mgr
    movhu (172,a2),d2
sd_diag_no_mgr:
    mov sp,a0
    add 20,a0
    call stock_get_tid,[a2],4
    cmp 0,d0
    bne sd_ret                          /* non-task / ISR: retry on next press */
    movhu (20,sp),d0
    asl 16,d2
    or d2,d0
    mov d0,(56,sp)                      /* diag[4] = (hls_tid << 16) | cur_tid */

    mov 0xf000,d1
    clr d2
    mov (media_stat_0),d0
    mov d0,(60,sp)
    cmp d1,d0
    bne sd_ms1
    mov 1,d2
sd_ms1:
    mov (media_stat_1),d0
    mov d0,(64,sp)
    cmp d1,d0
    bne sd_ms2
    mov 1,d2
sd_ms2:
    mov (media_stat_2),d0
    mov d0,(68,sp)
    cmp d1,d0
    bne sd_ms3
    mov 1,d2
sd_ms3:
    mov (media_stat_3),d0
    mov d0,(72,sp)
    cmp d1,d0
    bne sd_ms_done
    mov 1,d2
sd_ms_done:
    cmp 0,d2
    beq sd_ret                          /* not mounted yet: retry on next press */
    bra sd_mounted
.else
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
    beq sd_mounted
    mov (media_stat_1),d0
    cmp d1,d0
    beq sd_mounted
    mov (media_stat_2),d0
    cmp d1,d0
    beq sd_mounted
    mov (media_stat_3),d0
    cmp d1,d0
    bne sd_ret
.endif

sd_mounted:
    mov 0xffff,d0
    movhu d0,(bss_state_handle)
    clr d0
    mov d0,(4,sp)
    mov d0,(8,sp)
    mov d0,(28,sp)                      /* any_name flag */
.ifdef DIAG_MODE
    mov d0,(32,sp)
    mov d0,(36,sp)
.endif

    mov 2048,d0
    call stock_malloc,[],4
.ifdef DIAG_MODE
    mov a0,(76,sp)                      /* diag[9] = pbuf */
    cmp 0,a0
    bne sd_malloc_ok
    mov 1,d0
    mov d0,(28,sp)
    jmp sd_diag_dump
sd_malloc_ok:
.else
    cmp 0,a0
    beq sd_ret
.endif
    mov a0,(4,sp)

    mov a0,d0
    mov pool1_base,d1
    sub d1,d0
    cmp pool1_max_off,d0
.ifdef DIAG_MODE
    bhi sd_pool_bad
    btst 3,d0
    beq sd_pool_ok
sd_pool_bad:
    mov 2,d0
    mov d0,(28,sp)
    jmp sd_free_ret
sd_pool_ok:
.else
    bhi sd_free_ret
    btst 3,d0
    bne sd_free_ret
.endif

    /* Zero P+0..1887 (472 dwords) */
    mov a0,a2
    clr d0
    mov 472,d1
sd_zero_loop:
    mov d0,(a2)
    inc4 a2
    add -1,d1
    bne sd_zero_loop

    mov str_looks_path,a0
    mov str_mode_r,a1
    call stock_fopen,[],4
.ifdef DIAG_MODE
    mov a0,(80,sp)                      /* diag[10] = fp */
    cmp 0,a0
    bne sd_fopen_ok
    mov 3,d0
    mov d0,(28,sp)
    jmp sd_free_ret
sd_fopen_ok:
.else
    cmp 0,a0
    beq sd_free_ret
.endif
    mov a0,(8,sp)

    /* Read 64-B header into P+1920 */
    mov (4,sp),a0
    add 1920,a0
    mov 1,d0
    mov 64,d1
    mov (8,sp),a1
    call stock_fread,[d2,d3,a2,a3],24
.ifdef DIAG_MODE
    mov d0,(84,sp)                      /* diag[11] = hdr_read */
    mov (4,sp),a2
    add 1920,a2
    mov (a2),d1
    mov d1,(88,sp)                      /* diag[12] = first 4 bytes of file */
    cmp 64,d0
    beq sd_hdr_read_ok
    mov 4,d0
    mov d0,(28,sp)
    jmp sd_close_ret
sd_hdr_read_ok:
.else
    cmp 64,d0
    bne sd_close_ret
    mov (4,sp),a2
    add 1920,a2
    mov (a2),d0
.endif
.ifdef DIAG_MODE
    mov (a2),d0
    cmp 0x42375045,d0                   /* 'EP7B' */
    bne sd_hdr_bad
    movhu (4,a2),d0
    cmp 3,d0
    beq sd_ver_ok
    cmp 4,d0
    bne sd_hdr_bad
    movhu (36,a2),d1
    cmp 16,d1
    beq sd_ver_ok
sd_hdr_bad:
    mov 5,d0
    mov d0,(28,sp)
    jmp sd_close_ret
.else
    cmp 0x42375045,d0                   /* 'EP7B' */
    bne sd_close_ret
    movhu (4,a2),d0
    cmp 3,d0
    beq sd_ver_ok
    cmp 4,d0
    bne sd_close_ret
    movhu (36,a2),d1
    cmp 16,d1
    bne sd_close_ret
.endif
sd_ver_ok:
    mov d0,(20,sp)                      /* version (3 or 4) */
    movhu (6,a2),d0
    cmp 64,d0
.ifdef DIAG_MODE
    bne sd_hdr_bad
    movhu (26,a2),d0
    cmp 64,d0
    bne sd_hdr_bad
.else
    bne sd_close_ret
    movhu (26,a2),d0
    cmp 64,d0
    bne sd_close_ret
.endif

    movhu (24,a2),d2
    cmp 1,d2
.ifdef DIAG_MODE
    bcs sd_hdr_bad
    cmp 32,d2
    bhi sd_hdr_bad
    mov d2,(24,sp)
    mov d2,d0
    asl 6,d0
    mov (12,a2),d1
    cmp d0,d1
    bne sd_hdr_bad
.else
    bcs sd_close_ret
    cmp 32,d2
    bhi sd_close_ret
    mov d2,(24,sp)                      /* file_num_looks (1..32) */
    mov d2,d0
    asl 6,d0
    mov (12,a2),d1
    cmp d0,d1
    bne sd_close_ret
.endif

    cmp 30,d2
    bls sd_k_ok
    mov 30,d2
sd_k_ok:
    mov d2,(12,sp)                      /* num_looks = min(file_num_looks, 30) */
    clr d0
    mov d0,(16,sp)                      /* any_valid = 0 */

    /* Stream & parse v3 records (i = 0..num_looks-1) -> P + 448 + i*48 */
    clr d2
sd_v3_loop:
    mov (12,sp),d0
    cmp d0,d2
    bcc sd_v3_done

    mov (4,sp),a0
    add 1920,a0
    mov 1,d0
    mov 64,d1
    mov (8,sp),a1
    call stock_fread,[d2,d3,a2,a3],24
    cmp 64,d0
.ifdef DIAG_MODE
    beq sd_v3_rec_ok
    mov 6,d0
    mov d0,(28,sp)
    jmp sd_close_ret
sd_v3_rec_ok:
.else
    bne sd_close_ret
.endif

    mov (4,sp),a2
    add 1920,a2
    mov d2,d0
    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    mov (4,sp),a3
    add 448,a3
    add d0,a3
    clr d3

    /* 1. Grain (+24, 1..3) */
    movbu (24,a2),d0
    add -1,d0
    cmp 3,d0
    bcc sd_chk_wb
    add 1,d0
    movbu d0,(6,a3)
    or 16,d3

sd_chk_wb:
    /* 2. Per-Profile WB (+25 flags & 0x81 == 1, +26 ab -7..7, +27 gm -7..7) */
    movbu (25,a2),d0
    and 0x81,d0
    cmp 1,d0
    bne sd_chk_bloom
    movbu (26,a2),d0
    extb d0
    cmp -7,d0
    blt sd_chk_bloom
    cmp 7,d0
    bgt sd_chk_bloom
    movbu (27,a2),d1
    extb d1
    cmp -7,d1
    blt sd_chk_bloom
    cmp 7,d1
    bgt sd_chk_bloom
    movbu d0,(2,a3)
    movbu d1,(3,a3)
    or 8,d3

sd_chk_bloom:
    /* 3. Bloom / Halation / Clarity (+28 eff 1..3, +29 str 1..5, +47 tint 0..4) */
    movbu (28,a2),d0
    add -1,d0
    cmp 3,d0
    bcc sd_chk_split
    movbu (29,a2),d1
    add -1,d1
    cmp 5,d1
    bcc sd_chk_split
    add 1,d0
    add 1,d1
    movbu d0,(7,a3)
    movbu d1,(8,a3)
    movbu (47,a2),d0
    cmp 4,d0
    bls sd_tint_ok
    clr d0
sd_tint_ok:
    movbu d0,(9,a3)
    or 32,d3

sd_chk_split:
    /* 4. Split Toning (+61 sh, +62 hl) */
    clr d1
    movbu (61,a2),d0
    movbu d0,(4,a3)
    or d0,d1
    movbu (62,a2),d0
    movbu d0,(5,a3)
    or d0,d1
    cmp 0,d1
    beq sd_v3_name
    or 4,d3

sd_v3_name:
    movbu d3,(a3)
    mov (16,sp),d0
    or d3,d0
    mov d0,(16,sp)

    /* Copy & right-trim up to 12 printable ASCII name chars from +48..+59 -> dst+32..+44 */
    mov a2,a0
    add 48,a0
    mov a3,a1
    add 32,a1
    mov a1,a2                           /* a2 = last non-space write end (start = dst+32) */
    mov 12,d1
sd_ncp:
    movbu (a0),d0
    cmp 32,d0
    bcs sd_ncp_end
    cmp 127,d0
    bcc sd_ncp_end
    movbu d0,(a1)
    inc a1
    inc a0
    cmp 32,d0
    beq sd_ncp_sp
    mov a1,a2
sd_ncp_sp:
    add -1,d1
    bne sd_ncp
sd_ncp_end:
    clr d0
    movbu d0,(a2)                       /* NUL-terminate right after last non-space */
    movbu (32,a3),d0
    cmp 0,d0
    beq sd_v3_next
    mov (16,sp),d0
    or 64,d0                            /* any_name bit 6 in any_valid */
    mov d0,(16,sp)

sd_v3_next:
    inc d2
    bra sd_v3_loop

sd_v3_done:
    mov (20,sp),d0
    cmp 4,d0
    bne sd_close_now

    mov (24,sp),d0
    asl 6,d0
    add 64,d0
    mov (8,sp),a0
    mov 2,d1
    call stock_fseek,[d2,d3,a2,a3],20
.ifdef DIAG_MODE
    movhu d0,(92,sp)                    /* diag[13] low = fseek ret */
    cmp 0,d0
    beq sd_fseek_ok
    mov 7,d0
    mov d0,(28,sp)
    jmp sd_close_ret
sd_fseek_ok:
.else
    cmp 0,d0
    bne sd_close_ret
.endif

    /* Stream & parse v4 ext records (i = 0..num_looks-1) into P + 448 + i*48 */
    clr d2
sd_v4_loop:
    mov (12,sp),d0
    cmp d0,d2
    bcc sd_close_now

    mov (4,sp),a0
    add 1984,a0
    mov 1,d0
    mov 16,d1
    mov (8,sp),a1
    call stock_fread,[d2,d3,a2,a3],24
    cmp 16,d0
.ifdef DIAG_MODE
    beq sd_v4_rec_ok
    mov 8,d0
    mov d0,(28,sp)
    jmp sd_close_ret
sd_v4_rec_ok:
.else
    bne sd_close_ret
.endif

    mov (4,sp),a2
    add 1984,a2
    mov d2,d0
    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    mov (4,sp),a3
    add 448,a3
    add d0,a3
    movbu (a3),d3                       /* preserve v3 flags */

    /* 5. Base Curve (1..7) */
    movbu (a2),d0
    add -1,d0
    cmp 7,d0
    bcc sd_chk_mat
    add 1,d0
    movbu d0,(1,a3)
    or 2,d3

sd_chk_mat:
    /* 6. 3x3 Colour Matrix (+1..+6, -64..64) */
    mov 0,a1
    mov a2,a0
    add 1,a0
    mov 6,d1
sd_mat_chk:
    movbu (a0),d0
    extb d0
    cmp -64,d0
    blt sd_v4_commit
    cmp 64,d0
    bgt sd_v4_commit
    cmp 0,d0
    beq sd_mat_zero
    mov 1,a1
sd_mat_zero:
    inc a0
    add -1,d1
    bne sd_mat_chk
    cmp 0,a1
    beq sd_v4_commit

    movbu (1,a2),d0
    extb d0
    add d0,d0
    movhu d0,(14,a3)
    movbu (2,a2),d1
    extb d1
    add d1,d1
    movhu d1,(16,a3)
    add d1,d0
    mov 256,d1
    sub d0,d1
    movhu d1,(12,a3)

    movbu (3,a2),d0
    extb d0
    add d0,d0
    movhu d0,(18,a3)
    movbu (4,a2),d1
    extb d1
    add d1,d1
    movhu d1,(22,a3)
    add d1,d0
    mov 256,d1
    sub d0,d1
    movhu d1,(20,a3)

    movbu (5,a2),d0
    extb d0
    add d0,d0
    movhu d0,(24,a3)
    movbu (6,a2),d1
    extb d1
    add d1,d1
    movhu d1,(26,a3)
    add d1,d0
    mov 256,d1
    sub d0,d1
    movhu d1,(28,a3)
    or 1,d3

sd_v4_commit:
    movbu d3,(a3)
    mov (16,sp),d0
    or d3,d0
    mov d0,(16,sp)
    inc d2
    bra sd_v4_loop

sd_close_now:
    mov (8,sp),a0
    call stock_fclose,[d2,a2,a3],16
    clr d0
    mov d0,(8,sp)

    mov (16,sp),d0
    cmp 0,d0
.ifdef DIAG_MODE
    bne sd_commit_ok
    mov 9,d0
    mov d0,(28,sp)
    bra sd_free_ret
sd_commit_ok:
.else
    beq sd_free_ret
.endif

    mov (4,sp),a2                       /* a2 = P */
    mov (12,sp),d0                      /* num_looks (1..30) */
    movbu d0,(6,a2)
    /* num_banks = ceil(num_looks / 3) without div */
    add 2,d0
    clr d1
sd_div3:
    cmp 3,d0
    bcs sd_div3_done
    add -3,d0
    inc d1
    bra sd_div3
sd_div3_done:
    movbu d1,(7,a2)

    clr d0                              /* activate bank 0 */
    call bank_activate,[d2,d3,a2,a3],20

    mov 0x32564443,d0                   /* 'CDV2' */
    mov d0,(a2)

    mov a2,d0
    mov pool1_base,d1
    sub d1,d0
    add 1,d0
    movhu d0,(bss_state_handle)
.ifdef DIAG_MODE
    mov 10,d0
    mov d0,(28,sp)
    bra sd_diag_dump
.else
    bra sd_ret
.endif

sd_close_ret:
    mov (8,sp),a0
    cmp 0,a0
    beq sd_free_ret
    call stock_fclose,[d2,a2,a3],16
sd_free_ret:
    mov (4,sp),a0
    cmp 0,a0
.ifdef DIAG_MODE
    beq sd_diag_dump
    call stock_free,[],4

sd_diag_dump:
    mov (28,sp),d0
    movhu d0,(86,sp)                    /* diag[11] high16 = stage (1..10) */
    movhu (bss_state_handle),d0
    mov (16,sp),d1
    asl 16,d1
    or d1,d0
    mov d0,(96,sp)                      /* diag[14] = (any_valid<<16)|handle */

    mov 912,d0
    call stock_live_get,[],4
    movhu d0,(100,sp)                   /* diag[15] low16 = live_get(912) */
    mov 0xf6b1,d0
    clr d1
    mov 0,a0
    call stock_prop_get,[d2,d3],12
    movhu d0,(102,sp)                   /* diag[15] high16 = prop_get(0xf6b1) */

    mov 128,d0
    call stock_malloc,[],4
    cmp 0,a0
    beq sd_ret
    mov a0,(36,sp)

    mov sp,a1
    add 40,a1
    mov 16,d1
sd_diag_cp:
    mov (a1),d0
    mov d0,(a0)
    inc4 a1
    inc4 a0
    add -1,d1
    bne sd_diag_cp

    mov str_diag_path,a0
    mov str_mode_w,a1
    call stock_fopen,[],4
    cmp 0,a0
    beq sd_diag_free
    mov a0,(32,sp)

    mov (36,sp),a0
    mov 1,d0
    mov 64,d1
    mov (32,sp),a1
    call stock_fwrite,[d2,d3,a2,a3],24
    mov (32,sp),a0
    call stock_fclose,[d2,a2,a3],16

sd_diag_free:
    mov (36,sp),a0
    call stock_free,[],4
sd_ret:
    ret [d2,d3,a2,a3],124
.else
    beq sd_ret
    call stock_free,[],4
sd_ret:
    ret [d2,d3,a2,a3],44
.endif

/* ==================== 5. SEC 8 SLOT LOOKUP + PIXEL FX ==================== */

.section .cad_code,"ax"
.global get_color_slot, mix_apply, curve_apply, wl_apply, grain_mod

.balign 4
get_color_slot:
    mov d0,d2
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool1_max_off,d0
    bhi gcs_null
    btst 3,d0
    bne gcs_null
    mov pool1_base,a3
    add d0,a3
    mov (a3),d0
    cmp 0x32564443,d0
    bne gcs_null
    movbu (4,a3),d0
    and d2,d0
    beq gcs_null

    mov 912,d0
    call stock_live_get,[],4
    add -1,d0
    cmp 3,d0
    bcc gcs_null

    mov d0,d1
    asl 5,d0
    asl 4,d1
    add d1,d0
    add 16,d0
    mov a3,a0
    add d0,a0
    movbu (a0),d0
    and d2,d0
    beq gcs_null
    ret [d2,d3,a2,a3],20
gcs_null:
    mov 0,a0
    ret [d2,d3,a2,a3],20

.balign 4
mix_apply:
    add -32,sp
    mov a2,(24,sp)
    mov a3,(28,sp)

    mov 1,d0
    call get_color_slot,[d2,d3,a2,a3],20
    cmp 0,a0
    beq mix_miss

    mov a0,a1
    add 12,a1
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
    call get_color_slot,[d2,d3,a2,a3],20
    cmp 0,a0
    beq curve_done

    movbu (1,a0),d0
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
    call get_color_slot,[d2,d3,a2,a3],20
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
    call get_color_slot,[d2,d3,a2,a3],20
    cmp 0,a0
    beq gm_restore
    movbu (6,a0),d0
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

/* ==================== 5. SPLIT TONING + COMBINER 11 (STILL IN SEC 8) ==================== */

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

/* Channel-parameterized helper for split_apply:
 *   d0 = channel index (0, 1, 2), d1 = base channel value (0..1023),
 *   a2 = sp (pointing to split_apply's frame: Ks=+4, Kh=+16, max=+28, ws=+56, wh=+60).
 * Returns clamped & monotonic channel value in d0 (0..1023).
 * Frame: [d2,d3,a2,a3],28 -> (4,sp)=base, (8,sp)=ch*4, (0,sp)=outgoing.
 */
bend_ch:
    mov d1,(4,sp)
    asl2 d0
    mov d0,(8,sp)
    mov a2,a0
    add d0,a0
    mov (4,a0),d0                       /* Ks[ch] */
    mov (56,a2),d1                      /* ws */
    call smul10,[d2,d3],12
    mov d0,d2                           /* ks_ws */
    mov (8,sp),d0
    mov a2,a0
    add d0,a0
    mov (16,a0),d0                      /* Kh[ch] */
    mov (60,a2),d1                      /* wh */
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
    mov (28,a0),d1                      /* running_max[ch] */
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
    call get_color_slot,[d2,d3,a2,a3],20
    cmp 0,a0
    beq sp_done
    mov a0,a3

    movbu (4,a3),d0
    mov sp,a1
    add 4,a1
    call decode_split_k,[d2,d3,a2,a3],20
    movbu (5,a3),d0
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
    /* Use G (bits 19:10) as base t in 0..1023 for ws/wh */
    mov d3,d0
    lsr 10,d0
    and 1023,d0
    mov 1023,d1
    sub d0,d1
    mov d0,a2                           /* t */
    mov d1,a1                           /* s */
    call umul10,[d2,d3],8
    lsr 10,d0
    mov d0,a0                           /* ts */
    mov a1,d1
    call umul10,[d2,d3],8
    lsr 10,d0
    mov d0,(56,sp)                      /* ws */
    mov a0,d0
    mov a2,d1
    call umul10,[d2,d3],8
    lsr 10,d0
    mov d0,(60,sp)                      /* wh */

    mov sp,a2
    /* Ch 0 (R) */
    clr d0
    mov d3,d1
    and 1023,d1
    call bend_ch,[d2,d3,a2,a3],28
    mov d0,a1                           /* out = R' */
    /* Ch 1 (G) */
    mov 1,d0
    mov d3,d1
    lsr 10,d1
    and 1023,d1
    call bend_ch,[d2,d3,a2,a3],28
    asl 10,d0
    mov a1,d1
    or d0,d1
    mov d1,a1                           /* out |= G' << 10 */
    /* Ch 2 (B) */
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
    call get_color_slot,[d2,d3,a2,a3],20
    cmp 0,a0
    beq c11_stock
    mov a0,a1

    movbu (7,a1),d0
    movbu (8,a1),d1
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
    movbu (9,a1),d1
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
    jmp stock_c11_handler
