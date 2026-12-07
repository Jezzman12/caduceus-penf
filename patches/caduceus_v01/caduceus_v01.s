/* Caduceus for Olympus PEN-F (v0.1): SD LOOKS.BIN v4 loader + 3x3 Colour Mix
 * Based on Caduceus for the Olympus PEN E-P7 by cakelesscoder (Apache-2.0).
 * Target: Olympus PEN-F 3.1 build 3101 (layered cleanly on top of PEN-F HSL).
 *
 * Safety invariants:
 * - No mul/div/setlb/0xfb instructions.
 * - No writes into cached .text (0x60...); runtime state uses uncached 0xa115b700+.
 * - Boot-safe: Section 2 & Section 3 trampolines check (0xa1c58404) == 0xFF before
 *   ever branching into Section 8 (0x6115b020+).
 * - Zero-card / bad-file / non-COLOR miss path replays exact stock instructions.
 */

/* --- Hook 1: appevent_get (Sec 2, 0x602ed5fb) ---
 * Displaced 5-byte instruction: call 0x602edc04,[],4  (cd 09 06 00 04)
 */
.section .sd_hook,"ax"
    jmp sd_trampoline

/* --- Hook 2: 3x3 Colour Matrix pack site (Sec 3, 0x604f4649) ---
 * Displaced 5-byte instruction: call 0x604f4418,[d2,a2,a3],12  (cd cf fd b0 0c)
 */
.section .mix_hook,"ax"
    jmp mix_trampoline

/* --- Sec 2 Trampoline (0x60427fb0..0x60428000, max 80 B) ---
 * Always resident with Sec 2. Fast-paths every non-half-press event.
 */
.section .sd_trampoline,"ax"
.global sd_trampoline
sd_trampoline:
    cmp 0x02000100,d0
    bne sd_tramp_stock
    movbu (0xa1c58404),d1
    cmp 0xff,d1
    bne sd_tramp_stock
    movbu (state_uncached),d1
    cmp 0,d1
    bne sd_tramp_stock
    call sd_load_looks,[d2,d3,a2,a3],32
    mov (52,sp),d0
sd_tramp_stock:
    call stock_event_filter,[],4
    jmp sd_hook_resume

/* --- Sec 3 Trampoline (0x6069b7bc..0x6069b800, max 68 B) ---
 * Always resident with Sec 3. Fast-paths non-COLOR, early boot, or no loaded mix.
 */
.section .mix_trampoline,"ax"
.global mix_trampoline
mix_trampoline:
    cmp 11,d3
    bne mix_tramp_stock
    movbu (0xa1c58404),d0
    cmp 0xff,d0
    bne mix_tramp_stock
    movbu (state_uncached + 1),d0
    cmp 0,d0
    beq mix_tramp_stock
    jmp mix_apply
mix_tramp_stock:
    call stock_matrix_pack,[d2,a2,a3],12
    jmp mix_hook_resume

/* --- Sec 8 Main Code (0x6115b020..0x6115b6ff) --- */
.section .cad_code,"ax"
.global sd_load_looks, mix_apply

/* sd_load_looks: called with CALL [d2,d3,a2,a3],32
 * Reads C:\PENFMOD\LOOKS.BIN (Caduceus v4 format), validates header and
 * extension matrix records for COLOR1..COLOR3, and populates state_uncached.
 * Local stack slots (32-byte frame -> sp+4..sp+31 usable; sp+0..3 outgoing):
 *   (4,sp)  = malloc scratch buffer ptr (128 B)
 *   (8,sp)  = FILE* handle
 *   (12,sp) = count k = min(n, 3)
 *   (16,sp) = valid_mask accumulator
 */
sd_load_looks:
    /* Set latch immediately so we never retry until next power-on */
    mov 1,d0
    movbu d0,(state_uncached)
    movbu d0,(state_uncached + 3)       /* status = 1 (attempted / no file) */
    clr d0
    mov d0,(4,sp)
    mov d0,(8,sp)

    /* Allocate 128-byte scratch buffer via kernel malloc */
    mov 128,d0
    call stock_malloc,[],4
    cmp 0,a0
    beq sd_ret
    mov a0,(4,sp)

    /* fopen("C:\\PENFMOD\\LOOKS.BIN", "r") */
    mov str_looks_path,a0
    mov str_mode_r,a1
    call stock_fopen,[],4
    cmp 0,a0
    beq sd_free_ret
    mov a0,(8,sp)

    /* status = 2 (opened, validating header) */
    mov 2,d0
    movbu d0,(state_uncached + 3)

    /* fread(buf, 1, 64, fh) */
    mov (4,sp),a0
    mov 1,d0
    mov 64,d1
    mov (8,sp),a1
    call stock_fread,[d2,d3,a2,a3],24
    cmp 64,d0
    bne sd_close_ret

    /* Validate Caduceus v4 header in buf (a2) */
    mov (4,sp),a2
    mov (a2),d0
    cmp 0x42375045,d0                   /* 'EP7B' little-endian */
    bne sd_close_ret
    movhu (4,a2),d0
    cmp 4,d0                            /* version == 4 */
    bne sd_close_ret
    movhu (6,a2),d0
    cmp 64,d0                           /* hdr_len == 64 */
    bne sd_close_ret
    movhu (26,a2),d0
    cmp 64,d0                           /* rec_len == 64 */
    bne sd_close_ret
    movhu (36,a2),d0
    cmp 16,d0                           /* ext_len == 16 */
    bne sd_close_ret

    /* n = u16(buf+24), require 1 <= n <= 32 */
    movhu (24,a2),d2
    cmp 1,d2
    bcs sd_close_ret
    cmp 32,d2
    bhi sd_close_ret

    /* Check payload == n * 64 (n << 6) */
    mov d2,d0
    asl 6,d0
    mov (12,a2),d1
    cmp d0,d1
    bne sd_close_ret

    /* Extension offset = 64 + (n << 6); fseek(fh, off, 2=SEEK_SET) */
    add 64,d0
    mov (8,sp),a0
    mov 2,d1
    call stock_fseek,[d2,d3,a2,a3],20
    cmp 0,d0
    bne sd_close_ret

    /* k = min(n, 3) */
    cmp 3,d2
    bls sd_k_ok
    mov 3,d2
sd_k_ok:
    mov d2,(12,sp)

    /* Read k * 16 bytes into buf: size = 1, count = k << 4 */
    mov d2,d1
    asl 4,d1
    mov (4,sp),a0
    mov 1,d0
    mov (8,sp),a1
    call stock_fread,[d2,d3,a2,a3],24
    mov (12,sp),d1
    asl 4,d1
    cmp d1,d0
    bne sd_close_ret

    /* Close file immediately before parsing */
    mov (8,sp),a0
    call stock_fclose,[d2,a2,a3],16
    clr d0
    mov d0,(8,sp)

    /* Parse k extension records (16 B each) at buf into state_uncached + 0x10 */
    clr d0
    mov d0,(16,sp)                      /* valid_mask = 0 */
    mov (4,sp),a2                       /* src = &ext[p] */
    mov state_uncached + 0x10,a3        /* dst = &mat[p][0] */
    clr d2                              /* p = 0 */
sd_slot_loop:
    mov (12,sp),d0
    cmp d0,d2
    bcc sd_parse_done

    /* Validate all 6 signed bytes at (1..6, a2) in [-64, 64] and check non-zero */
    clr d3                              /* any_nonzero = 0 */
    mov a2,a0
    add 1,a0
    mov 6,d1
sd_chk_loop:
    movbu (a0),d0
    extb d0
    cmp -64,d0
    blt sd_slot_next                    /* invalid byte -> skip slot */
    cmp 64,d0
    bgt sd_slot_next
    or d0,d3
    inc a0
    add -1,d1
    bne sd_chk_loop

    cmp 0,d3
    beq sd_slot_next                    /* all 6 zeros -> neutral, keep bit 0 */

    /* Row 0: b01 = m01<<1, b02 = m02<<1, b00 = 256 - b01 - b02 */
    movbu (1,a2),d0
    extb d0
    add d0,d0
    movhu d0,(2,a3)
    movbu (2,a2),d1
    extb d1
    add d1,d1
    movhu d1,(4,a3)
    add d1,d0
    mov 256,d1
    sub d0,d1
    movhu d1,(0,a3)

    /* Row 1: b10 = m10<<1, b12 = m12<<1, b11 = 256 - b10 - b12 */
    movbu (3,a2),d0
    extb d0
    add d0,d0
    movhu d0,(6,a3)
    movbu (4,a2),d1
    extb d1
    add d1,d1
    movhu d1,(10,a3)
    add d1,d0
    mov 256,d1
    sub d0,d1
    movhu d1,(8,a3)

    /* Row 2: b20 = m20<<1, b21 = m21<<1, b22 = 256 - b20 - b21 */
    movbu (5,a2),d0
    extb d0
    add d0,d0
    movhu d0,(12,a3)
    movbu (6,a2),d1
    extb d1
    add d1,d1
    movhu d1,(14,a3)
    add d1,d0
    mov 256,d1
    sub d0,d1
    movhu d1,(16,a3)

    /* Set bit p in valid_mask */
    mov 1,d0
    asl d2,d0
    mov (16,sp),d1
    or d0,d1
    mov d1,(16,sp)

sd_slot_next:
    add 16,a2
    add 20,a3
    inc d2
    bra sd_slot_loop

sd_parse_done:
    mov (16,sp),d0
    movbu d0,(state_uncached + 1)       /* valid_mask */
    mov (12,sp),d0
    movbu d0,(state_uncached + 2)       /* loaded_count */
    mov 3,d0
    movbu d0,(state_uncached + 3)       /* status = 3 (OK) */

sd_close_ret:
    mov (8,sp),a0
    cmp 0,a0
    beq sd_free_ret
    call stock_fclose,[d2,a2,a3],16
sd_free_ret:
    mov (4,sp),a0
    call stock_free,[],4
sd_ret:
    ret [d2,d3,a2,a3],32

/* mix_apply: jumped to from mix_trampoline (still on 0x604f45a6's stack frame!)
 * Live inputs at 0x604f4649:
 *   d2 = dst ptr (caller_sp + 48)
 *   a2 = stock Q7 3x3 matrix ptr
 *   a0 = d2, a1 = a2
 * Must preserve d2, d3, a2, a3, caller stack, and finish by running
 * stock_matrix_pack(a0=d2, a1=final_mat) and jumping to mix_hook_resume.
 */
.balign 4
mix_apply:
    /* Reserve 32 B on stack:
     *   (0..3,sp)  outgoing call slot
     *   (4..23,sp) 20-byte scratch Q7 output matrix (disjoint from a2!)
     *   (24,sp)    saved a2
     *   (28,sp)    saved a3
     */
    add -32,sp
    mov a2,(24,sp)
    mov a3,(28,sp)

    /* Query active COLOR profile number via LIVE getter (setting 912 -> 1..3) */
    mov 912,d0
    call stock_live_get,[],4
    add -1,d0                           /* idx = prof - 1 (0..2) */
    cmp 3,d0
    bcc mix_miss

    /* Check valid_mask bit idx */
    mov d0,a1                           /* save idx in a1 */
    mov 1,d1
    asl d0,d1
    movbu (state_uncached + 1),d0
    and d1,d0
    beq mix_miss

    /* Compute mat_ptr = state_uncached + 0x10 + idx * 20 (no mul!) */
    mov a1,d0                           /* idx */
    mov d0,d1
    asl 4,d0                            /* idx * 16 */
    asl 2,d1                            /* idx * 4 */
    add d1,d0                           /* idx * 20 */
    mov state_uncached + 0x10,a1
    add d0,a1                           /* a1 = B_Q8 matrix ptr */

    /* Call stock 3x3 matmul: 0x604f41b9(a0=dst, d0=A_Q7, a1=B_Q8) */
    mov sp,a0
    add 4,a0                            /* a0 = sp + 4 (scratch dst) */
    mov (24,sp),d0                      /* d0 = original a2 (stock Q7 mat) */
    call stock_matrix_mul,[d2,d3,a2,a3],116

    /* Pack multiplied matrix (sp + 4) into d2 via stock_matrix_pack */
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
str_looks_path:
    .asciz "C:\\PENFMOD\\LOOKS.BIN"
str_mode_r:
    .asciz "r"

/* --- Runtime State Block in Sec 8 (0x6115b700, zero-initialized in flash,
 * accessed via uncached alias 0xa115b700) --- */
.section .cad_state,"aw"
.balign 4
    .zero 80
