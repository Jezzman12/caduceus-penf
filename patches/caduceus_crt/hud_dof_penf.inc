/* Caduceus PEN-F v0.6.0-dof — Live-View Focus Distance Bar with Depth of Field
 * Ported from yogihybo/Olympus-EM5ii-Firmware (Apache-2.0) to Olympus PEN-F 3.1 (build 3101).
 *
 *   0.5     1      2.5    5     10          30  inf
 *                                                m
 *  [====|====|====[#####|#####]====|====|=========|====]
 *                       ^ focus (white box), [###] DoF span (blue)
 *
 * Scale: x = (32 log2(s mm) - L0) * SPAN / LSPAN (0.25 m .. 30 m), infinity at INF_X.
 * Layout on Panel 10 (640 x 480 / 720 x 480): bar x=160..560 y=398, labels y=374.
 * Clears bottom exposure row (y >= 427) and EVF right icons (x >= 571).
 * Also follows stock Shutter Speed widget (child[83], id=43) IsVisible so INFO clean-screen hides the bar!
 * Pure shift-and-add umul32_64 / div64_32 (zero mul/mulu/div/divu/setlb/0xfb).
 */

    .equ    HUD_OFF,        7360
    .equ    S_PANEL,        0
    .equ    S_W,            4
    .equ    S_DIST,         52
    .equ    S_FL2,          56
    .equ    S_AV,           60
    .equ    S_VIS,          64
    .equ    S_EVT,          68
    .equ    S_DBG0,         72
    .equ    S_DBG1,         76
    .equ    S_DBG2,         80
    .equ    S_BUF,          84
    .equ    S_FLIP,         88
    .equ    S_XF,           92
    .equ    S_XN,           96
    .equ    S_XR,           100
    .equ    S_LO,           104
    .equ    S_HI,           108
    .equ    S_K,            112
    .equ    S_PTR,          116
    .equ    S_MAGIC,        120
    .equ    STATE_MAGIC,    0x42445548      /* "HUDB" */
    .equ    NW,             12
    .equ    BAR_H,          12
    .equ    SPAN,           310
    .equ    INF_X,          334
    .equ    BW,             340
    .equ    L0,             255
    .equ    LSPAN,          220
    .equ    BAR_HDR,        ((BAR_H - 1) | ((BW - 1) << 12) | (0x03 << 24))
    .equ    BUF_SIZE,       8192
    .equ    BITS_A,         64
    .equ    BITS_STRIDE,    2112
    .equ    ID_BAR,         496             /* Stock Panel 10 IDs go up to 253 */
    .equ    PANEL10_VTABLE, 0x60ea892c
    .equ    EVT_LV_TICK,    0xf001
    .equ    C_MARK,         4               /* white */
    .equ    C_EDGE,         16              /* black */
    .equ    C_TRACK,        17              /* translucent dark gray */
    .equ    C_DOF,          51              /* blue */
    .equ    INF_W,          17
    .equ    INF_H,          21
    .equ    INF_SIZE,       260
    .equ    DOT_W,          5
    .equ    DOT_H,          5
    .equ    DOT_SIZE,       36
    .equ    LAB0A_X,        31
    .equ    DOT0_X,         43
    .equ    LAB0B_X,        48
    .equ    LAB1_X,         84
    .equ    LAB2A_X,        135
    .equ    DOT2_X,         147
    .equ    LAB2B_X,        152
    .equ    LAB3_X,         188
    .equ    LAB4_X,         227
    .equ    LAB5_X,         298
    .equ    BAR_X0,         96
    .equ    BAR_Y,          398
    .equ    LAB_Y,          374
    .equ    DOT_Y,          16

/* ---- Part A: Sec 4 (.sec4_crt_ui tail) — hud_hook + leaf helpers ---- */
.section .sec4_crt_ui,"ax"
.global hud_hook

.balign 4
hud_hook:
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne hh_call_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool2_max_sh6,d0
    bhi hh_call_stock
    asl 6,d0
    mov pool2_base,a1
    add d0,a1
    mov (a3),d1                             /* save event code BEFORE filter may consume it */
    mov d1,(HUD_OFF + S_EVT,a1)

hh_call_stock:
    mov a3,a0
    call stock_gui_event_filter,[d2,a2,a3],176

    movbu (sec_loaded_mask),d1
    cmp 0xff,d1
    bne hh_done
    movhu (bss_state_handle),d1
    add -1,d1
    cmp pool2_max_sh6,d1
    bhi hh_done
    asl 6,d1
    mov pool2_base,a1
    add d1,a1
    mov (HUD_OFF + S_EVT,a1),d1
    cmp EVT_LV_TICK,d1
    bne hh_done

    add -8,sp
    mov d0,(4,sp)                           /* preserve stock_gui_event_filter return d0 */
    mov a1,a0
    call hud_update,[d2,d3,a2,a3],108
    mov (4,sp),d0
    add 8,sp
hh_done:
    jmp hud_hook_resume

/* Pure shift-and-add unsigned 32x32->64 multiply: d0 * d1 -> d1:d0 (zero mulu/MDR). */
.balign 4
umul32_64:
    clr d2
    clr d3
    mov 0,a2
um64_lp:
    cmp 0,d1
    beq um64_dn
    btst 1,d1
    beq um64_sh
    add d0,d2
    bcc um64_nc1
    add 1,d3
um64_nc1:
    add a2,d3
um64_sh:
    add a2,a2
    add d0,d0
    bcc um64_nc2
    add 1,a2
um64_nc2:
    lsr 1,d1
    bra um64_lp
um64_dn:
    mov d2,d0
    mov d3,d1
    ret [d2,d3,a2,a3],16

/* Pure shift-and-subtract unsigned 64/32 divide: (d1:d0) / a1 -> q=d0, r=d1 (needs d1 < a1). */
.balign 4
div64_32:
    mov 32,d3
d64_lp:
    add d1,d1
    clr d2
    bcc d64_nc0
    mov 1,d2
d64_nc0:
    add d0,d0
    bcc d64_nc1
    or 1,d1
d64_nc1:
    cmp 0,d2
    bne d64_sub
    cmp a1,d1
    bcs d64_nx
d64_sub:
    sub a1,d1
    or 1,d0
d64_nx:
    add -1,d3
    bne d64_lp
    ret [d2,d3],8

/* d0 = pos_of(d0 = mm): bar x in 0..SPAN, or INF_X for 0xffffffff. */
.balign 4
pos_of:
    cmp -1,d0
    bne po_nz
    mov INF_X,d0
    ret [],4
po_nz:
    cmp 0,d0
    beq po_zero
    mov 31,d1
po_norm:
    cmp 0,d0
    blt po_got
    add d0,d0
    add -1,d1
    bra po_norm
po_got:
    asl 5,d1
    lsr 26,d0
    and 31,d0
    mov d0,a0
    add hud_log_frac,a0
    movbu (a0),d0
    add d1,d0
    add -L0,d0
    blt po_zero
    mov SPAN,d1
    call umul32_64,[d2,d3,a2,a3],16
    mov LSPAN,a1
    call div64_32,[d2,d3],8
    cmp SPAN,d0
    bls po_ret
    mov SPAN,d0
po_ret:
    ret [],4
po_zero:
    clr d0
    ret [],4

/* d0 = colour(d0 = x, d1 = row), a2 = state */
.balign 4
hud_colour:
    mov (S_XF,a2),a0
    add -2,a0
    sub a0,d0
    cmp 6,d0
    bcc hc_not_mark
    cmp 3,d1
    bcs hc_not_mark
    cmp BAR_H - 4,d1
    bhi hc_not_mark
    cmp 0,d0
    beq hc_edge
    cmp 5,d0
    beq hc_edge
    mov C_MARK,d0
    retf [],0
hc_not_mark:
    add a0,d0
    cmp 2,d1
    beq hc_edge
    cmp BAR_H - 3,d1
    beq hc_edge
    cmp 2,d1
    bcs hc_trans
    cmp BAR_H - 3,d1
    bhi hc_trans
    mov (S_XN,a2),a0
    cmp a0,d0
    bcs hc_track
    mov (S_XR,a2),a0
    cmp a0,d0
    bhi hc_track
    mov C_DOF,d0
    retf [],0
hc_track:
    mov C_TRACK,d0
    retf [],0
hc_edge:
    mov C_EDGE,d0
    retf [],0
hc_trans:
    clr d0
    retf [],0

/* hud_emit(d0 = 10-bit RLE code), a2 = state: packs 6 codes per u64 at S_PTR */
.balign 4
hud_emit:
    mov (S_K,a2),d1
    cmp 0,d1
    bne he_1
    mov d0,(S_LO,a2)
    clr d0
    mov d0,(S_HI,a2)
    bra he_inc
he_1:
    cmp 1,d1
    bne he_2
    asl 10,d0
    bra he_or_lo
he_2:
    cmp 2,d1
    bne he_3
    asl 20,d0
    bra he_or_lo
he_3:
    cmp 3,d1
    bne he_4
    mov d0,a0
    asl 30,d0
    mov (S_LO,a2),d1
    or d1,d0
    mov d0,(S_LO,a2)
    mov a0,d0
    lsr 2,d0
    mov d0,(S_HI,a2)
    bra he_inc
he_4:
    cmp 4,d1
    bne he_5
    asl 8,d0
    bra he_or_hi
he_5:
    asl 18,d0
    mov (S_HI,a2),d1
    or d1,d0
    mov (S_PTR,a2),a0
    mov (S_LO,a2),d1
    mov d1,(a0)
    mov d0,(4,a0)
    add 8,a0
    mov a0,(S_PTR,a2)
    clr d0
    mov d0,(S_K,a2)
    retf [],0
he_or_hi:
    mov (S_HI,a2),d1
    or d1,d0
    mov d0,(S_HI,a2)
    bra he_inc
he_or_lo:
    mov (S_LO,a2),d1
    or d1,d0
    mov d0,(S_LO,a2)
he_inc:
    mov (S_K,a2),d0
    inc d0
    mov d0,(S_K,a2)
    retf [],0

/* set_vis_all(d0 = 0|1), a2 = state */
.balign 4
hud_set_vis_all:
    mov d0,d2
    clr d3
hsv_lp:
    mov d3,d0
    asl2 d0
    add a2,d0
    mov d0,a0
    mov (S_W,a0),a0
    mov d2,d0
    call stock_win_setvis,[d2,d3,a2],16
    inc d3
    cmp NW,d3
    bcs hsv_lp
    ret [d2,d3],12

/* a0 = create_hud_widget(panel=a3, desc=a1); preserves a2, a3 */
.balign 4
hud_create_widget:
    movhu (a1),d0
    mov a3,d1
    call stock_create_instance,[d2,a2,a3],24
    cmp 0,a0
    beq hcw_ret
    mov a0,a2
    mov a0,a1
    mov a3,a0
    call stock_panel_addchild,[a2],8
    mov a2,a0
    mov a3,a1
    call stock_gcontrol_oncreate,[],0
    mov a2,a0
hcw_ret:
    ret [a2],8

/* alloc_buffers(a2 = state): allocates 8192 B uncached Class-2 block for double-buffered RLE bar */
.balign 4
hud_alloc_buffers:
    mov BUF_SIZE,d0
    call stock_malloc,[],4
    cmp 0,a0
    beq hab_ret
    mov a0,(S_BUF,a2)
    mov a0,a1
    mov a0,d2
    add BITS_A,d2
    mov 2,d1
hab_lp:
    mov 0x0e,d0
    movhu d0,(0,a1)
    mov BW,d0
    movhu d0,(2,a1)
    mov BAR_H,d0
    movhu d0,(4,a1)
    mov 8,d0
    movhu d0,(6,a1)
    clr d0
    mov d0,(8,a1)
    mov d0,(12,a1)
    mov d2,(16,a1)
    add BITS_STRIDE,d2
    add 20,a1
    add -1,d1
    bne hab_lp
    mov a0,(40,a0)
    mov a0,d0
    add 20,d0
    mov d0,(44,a0)
hab_ret:
    ret [d2,a2],12

/* hud_init_state(a2 = state): zero state once per boot and stamp STATE_MAGIC ("HUDB") */
.balign 4
hud_init_state:
    mov (S_MAGIC,a2),d0
    cmp STATE_MAGIC,d0
    beq his_ok
    mov a2,a0
    mov S_MAGIC / 4,d1
    clr d0
his_zero:
    mov d0,(a0)
    add 4,a0
    add -1,d1
    bne his_zero
    mov STATE_MAGIC,d0
    mov d0,(S_MAGIC,a2)
his_ok:
    mov 1,d0
    mov d0,(S_DBG0,a2)
    retf [],0

/* ---- Part B: Sec 4 (.sec4_crt_sd tail) — hud_update + hud_render ---- */
.section .sec4_crt_sd,"ax"
.global hud_update, hud_render

/* hud_update(a0 = P). Frame (108 B, 92 B locals): (16) kind, (64) s, (68) fl2, (72) av, (76) N_256, (84) H */
.balign 4
hud_update:
    add HUD_OFF,a0
    mov a0,a2
    call hud_init_state,[],0

    call stock_get_gscreen,[],0
    cmp 0,a0
    beq hu_ret
    mov (412,a0),a0                         /* GScreen + 412 = active panel */
    cmp 0,a0
    beq hu_ret
    mov (a0),d0
    cmp PANEL10_VTABLE,d0
    bne hu_ret
    mov a0,a3                               /* a3 = Panel 10 */
    mov 2,d0
    mov d0,(S_DBG0,a2)

    mov (S_BUF,a2),d0
    cmp 0,d0
    bne hu_chk_panel
    call hud_alloc_buffers,[d2,a2],12
    mov (S_BUF,a2),d0
    cmp 0,d0
    beq hu_ret

hu_chk_panel:
    mov (S_PANEL,a2),d0
    cmp d0,a3
    bne hu_create
    mov a3,a0
    mov ID_BAR,d0
    call stock_panel_getchild,[d2,d3,a2,a3],24
    mov (S_W,a2),d0
    cmp d0,a0
    beq hu_widgets_ok

hu_create:
    mov a3,(S_PANEL,a2)
    clr d3
hu_mk:
    mov d3,d0
    mov d0,d1
    add d1,d1
    add d1,d0
    asl2 d0
    add hud_items,d0
    mov d0,a0
    mov (8,a0),d2                           /* arg */
    mov (4,a0),d1                           /* kind */
    mov d1,(16,sp)
    mov (0,a0),a1                           /* descriptor */
    call hud_create_widget,[a2],8
    mov d3,d0
    asl2 d0
    add a2,d0
    mov d0,a1
    mov a0,(S_W,a1)
    cmp 0,a0
    beq hu_mk_next
    mov (16,sp),d0
    cmp 1,d0
    bne hu_mk_txt
    clr d0
    mov d2,a1
    call stock_img_sethandle,[],0
    bra hu_mk_next
hu_mk_txt:
    cmp 2,d0
    bne hu_mk_next
    mov d2,a1
    call stock_digit_settext,[],0
hu_mk_next:
    inc d3
    cmp NW,d3
    bcs hu_mk
    clr d0
    mov d0,(S_DIST,a2)
    mov d0,(S_VIS,a2)

hu_widgets_ok:
    /* Follow stock Shutter Speed (child[83] at panel+1124) visibility so INFO clean screen hides bar! */
    mov (1124,a3),a0
    cmp 0,a0
    beq hu_read_opt
    call stock_win_isvis,[],0
    cmp 0,d0
    beq hu_no_dist

hu_read_opt:
    clr d0
    call stock_lens_info_get,[],4
    cmp 0,a0
    beq hu_no_dist
    mov (12,a0),d0                          /* u32 focus distance in mm (0xffffffff = inf) */
    mov d0,(64,sp)
    cmp 0,d0
    beq hu_no_dist
    call stock_get_eff_focal_halfmm,[a2],8
    mov d0,(68,sp)
    cmp 0,d0
    beq hu_no_dist
    mov 0xa03a,d0                           /* Av (Q8.8) */
    clr d1
    mov 0,a0
    call stock_prop_get,[d2,d3],12
    mov d0,(72,sp)

    mov (S_VIS,a2),d0
    cmp 1,d0
    bne hu_redraw
    mov (64,sp),d0
    mov (S_DIST,a2),d1
    cmp d1,d0
    bne hu_redraw
    mov (68,sp),d0
    mov (S_FL2,a2),d1
    cmp d1,d0
    bne hu_redraw
    mov (72,sp),d0
    mov (S_AV,a2),d1
    cmp d1,d0
    beq hu_ret

hu_redraw:
    mov (64,sp),d0
    mov d0,(S_DIST,a2)
    mov (68,sp),d0
    mov d0,(S_FL2,a2)
    mov (72,sp),d0
    mov d0,(S_AV,a2)

    mov (64,sp),d0
    call pos_of,[],4
    mov d0,(S_XF,a2)
    mov d0,(S_XN,a2)
    mov d0,(S_XR,a2)

    mov (72,sp),d0
    call stock_av_to_f256,[],4
    cmp 0,d0
    beq hu_draw
    mov d0,(76,sp)                          /* N_256 = 256 * N */

    /* H - f = fl2^2 * 4267 / N_256 (c = 0.015 mm) */
    mov (68,sp),d0
    mov d0,d1
    call umul32_64,[d2,d3,a2,a3],16         /* fl2^2 fits in 32 bits (fl2 <= 4000) */
    mov 4267,d1
    call umul32_64,[d2,d3,a2,a3],16
    mov (76,sp),a1
    cmp a1,d1
    bcc hu_draw                             /* overflow guard */
    call div64_32,[d2,d3],8
    mov (68,sp),d1
    lsr 1,d1
    mov d0,a3                               /* a3 = H - f */
    add d1,d0
    mov d0,(84,sp)                          /* H */

    mov (64,sp),d2
    cmp -1,d2
    bne hu_finite
    call pos_of,[],4                        /* focused at inf: near = H, far = inf */
    mov d0,(S_XN,a2)
    mov INF_X,d0
    mov d0,(S_XR,a2)
    bra hu_draw

hu_finite:
    /* near = s * (H - f) / (H + s - 2f) */
    mov d2,d0
    mov a3,d1
    call umul32_64,[d2,d3,a2,a3],16
    mov (84,sp),a1
    add d2,a1
    mov (68,sp),d2
    sub d2,a1
    cmp a1,d1
    bcc hu_draw
    call div64_32,[d2,d3],8
    call pos_of,[],4
    mov d0,(S_XN,a2)

    mov INF_X,d0
    mov d0,(S_XR,a2)
    mov (64,sp),d2
    mov (84,sp),d0
    cmp d0,d2
    bcc hu_draw                             /* s >= H -> far = inf */
    /* far = s * (H - f) / (H - s) */
    mov d2,d0
    mov a3,d1
    call umul32_64,[d2,d3,a2,a3],16
    mov (84,sp),a1
    sub d2,a1
    cmp a1,d1
    bcc hu_draw                             /* quotient overflow -> inf */
    call div64_32,[d2,d3],8
    call pos_of,[],4
    mov d0,(S_XR,a2)

hu_draw:
    call hud_render,[d2,d3,a2,a3],28
    mov a0,a1
    mov (S_W,a2),a0
    cmp 0,a0
    beq hu_vis_chk
    clr d0
    call stock_img_sethandle,[],0
hu_vis_chk:
    mov (S_VIS,a2),d0
    cmp 1,d0
    beq hu_ret
    mov 1,d0
    call hud_set_vis_all,[d2,d3],12
    mov 1,d0
    mov d0,(S_VIS,a2)
    mov 4,d0
    mov d0,(S_DBG0,a2)
    bra hu_ret

hu_no_dist:
    mov (S_VIS,a2),d0
    cmp 0,d0
    beq hu_ret
    clr d0
    call hud_set_vis_all,[d2,d3],12
    clr d0
    mov d0,(S_VIS,a2)
hu_ret:
    ret [d2,d3,a2,a3],108

/* a0 = hud_render(a2 = state): builds alternating RLE 0x03 bar bitmap, returns handle ptr */
.balign 4
hud_render:
    mov (S_FLIP,a2),d0
    xor 1,d0
    mov d0,(S_FLIP,a2)
    mov (S_BUF,a2),a3
    mov d0,d1
    asl2 d1
    add d1,d0
    asl2 d0
    add a3,d0
    mov d0,a3
    mov (16,a3),a0
    mov BAR_HDR,d0
    mov d0,(a0)
    add 4,a0
    mov a0,(S_PTR,a2)
    clr d0
    mov d0,(S_K,a2)
    clr d2                                  /* row = 0..BAR_H-1 */
hr_row:
    clr d3                                  /* x = 0..BW-1 */
hr_col:
    mov d3,d0
    mov d2,d1
    call hud_colour,[],0
    mov d0,(4,sp)                           /* colour */
    mov 1,d0
    mov d0,(8,sp)                           /* run */
hr_run:
    mov (8,sp),d0
    cmp 4,d0
    bcc hr_emit
    add d3,d0
    cmp BW,d0
    bcc hr_emit
    mov d2,d1
    call hud_colour,[],0
    mov (4,sp),d1
    cmp d1,d0
    bne hr_emit
    mov (8,sp),d0
    inc d0
    mov d0,(8,sp)
    bra hr_run
hr_emit:
    mov (4,sp),d0
    asl2 d0
    mov (8,sp),d1
    add -1,d1
    or d1,d0
    call hud_emit,[],0
    mov (8,sp),d0
    add d0,d3
    cmp BW,d3
    bcs hr_col
    inc d2
    cmp BAR_H,d2
    bcs hr_row
    mov (S_K,a2),d0
    cmp 0,d0
    beq hr_done
    mov (S_PTR,a2),a0
    mov (S_LO,a2),d0
    mov d0,(a0)
    mov (S_HI,a2),d0
    mov d0,(4,a0)
    add 8,a0
    mov a0,(S_PTR,a2)
hr_done:
    mov (S_PTR,a2),d0
    mov (16,a3),d1
    sub d1,d0
    mov d0,(12,a3)
    mov (S_FLIP,a2),d0
    asl2 d0
    add 40,d0
    mov (S_BUF,a2),d1
    add d1,d0
    mov d0,a0
    ret [d2,d3,a2,a3],28

/* ---- Part C: Sec 8 (.cad_fx tail) — bitmaps, tables, hud_items ---- */
.section .cad_fx,"ax"
.global hud_log_frac
.balign 4
hud_log_frac:
    .byte   0, 1, 3, 4, 5, 7, 8, 9, 10, 11, 13, 14, 15, 16, 17, 18
    .byte   19, 20, 21, 22, 22, 23, 24, 25, 26, 27, 27, 28, 29, 30, 31, 31

.balign 8
hud_inf_bits:                               /* fmt 0x03, 17x21, 260 B */
    .long   0x03010014, 0x04110c44, 0x01100011, 0x04410443
    .long   0x004c1410, 0x04410010, 0x00401310, 0x84010014
    .long   0x00481404, 0x81404840, 0x00504004, 0xc4205010
    .long   0x01081004, 0x41404014, 0x01104004, 0x84011000
    .long   0x01104004, 0x44011000, 0x00401404, 0x01310814
    .long   0x00504204, 0x84005010, 0x00481404, 0x81404840
    .long   0x01004004, 0x01004c14, 0x01004410, 0x01404013
    .long   0x010c4410, 0x00011041, 0x01044311, 0xc0300c44
    .long   0x00000300, 0xc0300c03, 0x00040000, 0x84410044
    .long   0x01084410, 0x00100c44, 0x01001010, 0x01210012
    .long   0x00084410, 0xc1310001, 0x01001104, 0x44000402
    .long   0x00444104, 0x84004441, 0x01000100, 0x41110411
    .long   0x01001110, 0x44000402, 0x00444104, 0x84004441
    .long   0x01000100, 0x41110411, 0x01001110, 0x44000402
    .long   0x00444104, 0x84004441, 0x01000100, 0x41110411
    .long   0x01001110, 0x44400402, 0x01044510, 0x84410445
    .long   0x00000000

.balign 8
hud_dot_bits:                               /* fmt 0x03, 5x5, 36 B */
    .long   0x03004004, 0x04410844, 0x00401410, 0x84010014
    .long   0x01004004, 0x01404014, 0x01084410, 0x00000044
    .long   0x00000000

.balign 4
hud_clear_bits:                             /* fmt 0x03, 1x1 transparent */
    .long   0x03000000
    .hword  0, 0

.balign 4
hud_inf_handle:     .long hud_inf_record
hud_inf_record:     .hword 0x0e, INF_W, INF_H, 8
                    .long 0, INF_SIZE, hud_inf_bits + 0x40000000
hud_dot_handle:     .long hud_dot_record
hud_dot_record:     .hword 0x0e, DOT_W, DOT_H, 8
                    .long 0, DOT_SIZE, hud_dot_bits + 0x40000000
hud_clear_handle:   .long hud_clear_record
hud_clear_record:   .hword 0x0e, 1, 1, 8
                    .long 0, 12, hud_clear_bits + 0x40000000
hud_key_zero:       .long 0, 0
hud_extra:          .long 0, 0x0000ffff     /* exact PEN-F child[43] id=159 extra */
hud_list_one:       .hword 0xffff, 0, 0, 0, 0, 0, 310, 0
hud_t_0:            .hword 0x30, 0
hud_t_1:            .hword 0x31, 0
hud_t_2:            .hword 0x32, 0
hud_t_5:            .hword 0x35, 0
hud_t_10:           .hword 0x31, 0x30, 0
hud_t_30:           .hword 0x33, 0x30, 0

.balign 4
hud_items:
    .long hud_desc_bar,  1, hud_clear_handle
    .long hud_desc_inf,  1, hud_inf_handle
    .long hud_desc_dot,  1, hud_dot_handle
    .long hud_desc_dot2, 1, hud_dot_handle
    .long hud_desc_l0a,  2, hud_t_0
    .long hud_desc_l0b,  2, hud_t_5
    .long hud_desc_l1,   2, hud_t_1
    .long hud_desc_l2a,  2, hud_t_2
    .long hud_desc_l2b,  2, hud_t_5
    .long hud_desc_l3,   2, hud_t_5
    .long hud_desc_l4,   2, hud_t_10
    .long hud_desc_l5,   2, hud_t_30

/* ---- Part D: Sec 8 movp help string cave (0x61158e47..0x6115919c, 0 xrefs past +6) ---- */
.section .hud_movp_nul,"a"
    .ascii "movp\n\0"

.section .hud_rodata,"a"
    .macro  HUD_RECT x, y, w, h
    .hword  \x, \y, \w, \h, \x, \y, \w, \h
    .endm
    .macro  HUD_DIGITS id, x
    .hword  0x8013, \id
    .long   1f
    .long   1
    .long   hud_key_zero
    .hword  2, 0, 0x0e, 4
1:  .hword  BAR_X0 + \x, LAB_Y, 40, 22, BAR_X0 + \x, LAB_Y, 40, 22
    .endm
    .macro  HUD_IMAGE id, rect
    .hword  0x8003, \id
    .long   \rect
    .hword  9, 5
    .long   hud_key_zero
    .long   2, 0, 0, 0, 0
    .byte   1, 1, 0, 0
    .long   0, 0, 1
    .byte   2, 1, 0, 0
    .long   hud_list_one
    .long   hud_extra
    .long   0, 0, 100, 1, 0, 0
    .endm

.balign 4
hud_rect_bar:   HUD_RECT BAR_X0, BAR_Y, BW, BAR_H
hud_rect_inf:   HUD_RECT BAR_X0 + BW - INF_W / 2, LAB_Y + 1, INF_W, INF_H
hud_rect_dot:   HUD_RECT BAR_X0 + DOT0_X, LAB_Y + DOT_Y, DOT_W, DOT_H
hud_rect_dot2:  HUD_RECT BAR_X0 + DOT2_X, LAB_Y + DOT_Y, DOT_W, DOT_H

.balign 4
hud_desc_bar:   HUD_IMAGE 496, hud_rect_bar
.balign 4
hud_desc_inf:   HUD_IMAGE 497, hud_rect_inf
.balign 4
hud_desc_dot:   HUD_IMAGE 498, hud_rect_dot
.balign 4
hud_desc_dot2:  HUD_IMAGE 499, hud_rect_dot2
.balign 4
hud_desc_l0a:   HUD_DIGITS 500, LAB0A_X
.balign 4
hud_desc_l0b:   HUD_DIGITS 501, LAB0B_X
.balign 4
hud_desc_l1:    HUD_DIGITS 502, LAB1_X
.balign 4
hud_desc_l2a:   HUD_DIGITS 503, LAB2A_X
.balign 4
hud_desc_l2b:   HUD_DIGITS 504, LAB2B_X
.balign 4
hud_desc_l3:    HUD_DIGITS 505, LAB3_X
.balign 4
hud_desc_l4:    HUD_DIGITS 506, LAB4_X
.balign 4
hud_desc_l5:    HUD_DIGITS 507, LAB5_X
