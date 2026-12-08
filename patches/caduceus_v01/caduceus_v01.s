/* Caduceus for Olympus PEN-F (v0.2): SD LOOKS.BIN v4 loader + 3x3 Colour Mix
 * Based on Caduceus for the Olympus PEN E-P7 by cakelesscoder (Apache-2.0).
 * Target: Olympus PEN-F 3.1 build 3101 (layered cleanly on top of PEN-F HSL).
 *
 * Hard safety invariants (v0.2 — matches camera-proven E-P7 SD loader v3):
 * - ZERO runtime writes into flash-loaded firmware image RAM (0x60021020..0x6115b800
 *   or uncached alias 0xa0021020..0xa115b800). All image sections stay read-only.
 * - No mul/div/setlb/0xfb instructions.
 * - Boot-safe: Section 2 & Section 3 trampolines check (sec_loaded_mask) == 0xFF
 *   before ever branching into Section 8 (0x6115b020+).
 * - Full SD load gate: all 8 sections loaded + caller is HLS_EVENT task (verified
 *   via stock_get_tid against OlyHfwEventManager+172) + a medium reports MOUNT OK
 *   (0xF000) before latching or calling malloc/fopen.
 * - State handle (u16 at bss_state_handle = 0xa1c58406, boot-zeroed uncached .bss):
 *     0x0000        = not attempted this power-on
 *     0xFFFF        = attempted, no active LOOKS.BIN (fall back to stock)
 *     0x0001..0x8501 = loaded; heap block P = pool0_base + (h - 1)
 * - Kept Class-0 uncached heap block layout (128 B requested, 192 B stride):
 *     +0..+3   u32 magic 0x31564443 ('CDV1')
 *     +4       u8  valid_mask (bits 0..2 = COLOR 1..3)
 *     +5       u8  loaded_count (1..3)
 *     +16..+75 3 x 20 B Q8 3x3 matrices (9 x s16 + 2 B pad each)
 *     +80..+127 scratch space used only during fread of extension records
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
    movbu (sec_loaded_mask),d1
    cmp 0xff,d1
    bne sd_tramp_stock
    movhu (bss_state_handle),d1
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
    movbu (sec_loaded_mask),d0
    cmp 0xff,d0
    bne mix_tramp_stock
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool0_max_off,d0
    bhi mix_tramp_stock
    jmp mix_apply
mix_tramp_stock:
    call stock_matrix_pack,[d2,a2,a3],12
    jmp mix_hook_resume

/* --- Sec 8 Main Code (0x6115b020..0x6115b7ff, read-only) --- */
.section .cad_code,"ax"
.global sd_load_looks, mix_apply

/* sd_load_looks: called with CALL [d2,d3,a2,a3],32
 * Local stack slots (32-byte frame -> sp+4..sp+31 usable; sp+0..3 outgoing):
 *   (4,sp)  = malloc buffer ptr (128 B Class-0 uncached heap block)
 *   (8,sp)  = FILE* handle
 *   (12,sp) = count k = min(n, 3)
 *   (16,sp) = valid_mask accumulator
 *   (20,sp) = u16 local_tid (filled by stock_get_tid)
 */
sd_load_looks:
    /* Gate 1: OlyHfwEventManager must exist and hold a valid HLS_EVENT tid (1..0x7fff) */
    mov (event_mgr_ptr),a2
    cmp 0,a2
    beq sd_ret
    movhu (172,a2),d2
    cmp 0,d2
    beq sd_ret
    cmp 0x7fff,d2
    bhi sd_ret

    /* Gate 2: caller must be the HLS_EVENT task itself */
    mov sp,a0
    add 20,a0
    call stock_get_tid,[a2],4
    cmp 0,d0
    bne sd_ret
    movhu (20,sp),d0
    cmp d2,d0
    bne sd_ret

    /* Gate 3: at least one medium must report MOUNT OK (0xF000) */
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

sd_mounted:
    /* Latch attempted = 0xFFFF in boot-zeroed uncached .bss (never retry this power cycle) */
    mov 0xffff,d0
    movhu d0,(bss_state_handle)
    clr d0
    mov d0,(4,sp)
    mov d0,(8,sp)

    /* Allocate 128-byte Class-0 uncached heap block */
    mov 128,d0
    call stock_malloc,[],4
    cmp 0,a0
    beq sd_ret
    mov a0,(4,sp)

    /* Verify block lies wholly inside Class-0 uncached pool and is 4-byte aligned */
    mov a0,d0
    mov pool0_base,d1
    sub d1,d0
    cmp pool0_max_off,d0
    bhi sd_free_ret
    btst 3,d0
    bne sd_free_ret

    /* fopen("C:\\PENFMOD\\LOOKS.BIN", "r") */
    mov str_looks_path,a0
    mov str_mode_r,a1
    call stock_fopen,[],4
    cmp 0,a0
    beq sd_free_ret
    mov a0,(8,sp)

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

    /* Read k * 16 bytes (<= 48 B) into buf + 80 (disjoint from header/matrices at +0..+75) */
    mov d2,d1
    asl 4,d1
    mov (4,sp),a0
    add 80,a0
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

    /* Parse k extension records (16 B each) at buf+80 into buf+16 (20 B stride) */
    clr d0
    mov d0,(16,sp)                      /* valid_mask = 0 */
    mov (4,sp),a2
    add 80,a2                           /* src = buf + 80 */
    mov (4,sp),a3
    add 16,a3                           /* dst = buf + 16 */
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
    /* If no look has a non-neutral matrix, free the heap block and leave handle=0xFFFF */
    mov (16,sp),d0
    cmp 0,d0
    beq sd_free_ret

    /* Populate block header at buf+0..+5; write magic 'CDV1' before publishing handle */
    mov (4,sp),a2
    movbu d0,(4,a2)                     /* valid_mask */
    mov (12,sp),d0
    movbu d0,(5,a2)                     /* loaded_count */
    mov 0x31564443,d0                   /* 'CDV1' */
    mov d0,(a2)

    /* Publish handle h = (buf - pool0_base) + 1 into uncached .bss (keep buf allocated) */
    mov a2,d0
    mov pool0_base,d1
    sub d1,d0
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
    mov d0,a2                           /* save idx (0..2) in a2 */

    /* Resolve & validate uncached heap block pointer P = pool0_base + (h - 1) */
    movhu (bss_state_handle),d0
    add -1,d0
    cmp pool0_max_off,d0
    bhi mix_miss
    btst 3,d0
    bne mix_miss
    mov pool0_base,a3
    add d0,a3                           /* a3 = P (uncached Class-0 heap block) */
    mov (a3),d0
    cmp 0x31564443,d0                   /* verify 'CDV1' magic */
    bne mix_miss

    /* Check valid_mask bit idx */
    mov a2,d0
    mov 1,d1
    asl d0,d1
    movbu (4,a3),d0
    and d1,d0
    beq mix_miss

    /* Compute mat_ptr = P + 16 + idx * 20 (no mul!) */
    mov a2,d0                           /* idx */
    mov d0,d1
    asl 4,d0                            /* idx * 16 */
    asl 2,d1                            /* idx * 4 */
    add d1,d0                           /* idx * 20 */
    add 16,d0                           /* + 16 */
    mov a3,a1
    add d0,a1                           /* a1 = B_Q8 matrix ptr in uncached heap */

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
