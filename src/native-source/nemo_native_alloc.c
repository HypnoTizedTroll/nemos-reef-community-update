/* nemo_native_alloc.c - the game's guest heap in C, for KL's local package of Nemo's Reef Revival
   (switch NEMO_FIX_NATIVE_ALLOC=1, Python side: .deps/nemo_local_nativealloc.py). 2026-12-10.

   The allocator is the one of the installed game, native_platform.py GuestHeap (commit 02cc458, lines 112-160),
   step for step: requests are rounded up to 16 bytes (at least 16), the first free block in address order that is
   big enough is used from its start, a freed block is merged with its two neighbours, and every live allocation
   keeps (requested count, span). Nothing is zeroed and nothing is moved. The results are the same addresses.

   Loaded with ctypes. No Python C-API, so any Python version can load it. Build: build.cmd (MSVC, /MT, so players
   need no runtime installed). All state is in one NA record made by na_create; every heap operation takes its
   lock, because the fast engine runs guest code with Python's lock released.

   na_hook is the function the fast engine calls for the malloc and free import stubs (a hook row of its table,
   data = the NA record). The engine has put R0-R3, SP, LR, PC and CPSR into Unicorn before the call and reads them
   back afterwards (jit_dispatch.c, scratch). Like the compiled bridge's own C operations (native_bridge.c,
   nemo_hook) it reads R0 and LR, does the work, writes R0 and PC = LR. Anything unusual is not done here: a failed
   malloc (the game's errno must be set) or a free of a pointer that is not live (the game raises its own error) is
   handed, untouched, to the old road (the game's Python hook); a doubt about the engine is handed to Python. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>

#define API __declspec(dllexport)
#define NA_ABI 3

typedef int (*RegBatch)(void *uc, int *ids, void **values, int count);       /* uc_reg_read_batch */
typedef int (*RegWrite)(void *uc, int id, const void *value);                 /* uc_reg_write */
typedef void (*CodeHook)(void *uc, uint64_t address, uint32_t size, void *data);
typedef void (*DoubtHook)(int code, uint64_t address, uint32_t size);
typedef void (*GetRegs)(void *cpu, uint32_t *regs);                            /* jit_core dp_get_regs */
typedef uint64_t (*BridgeCounter)(void *bridge, unsigned which);              /* nemo_bridge nemo_counter */

enum { DOUBT_MISMATCH = 1, DOUBT_LOST = 2, DOUBT_WRITE = 3, DOUBT_INTERNAL = 4 };
enum { C_MALLOC = 0, C_FREE = 1, C_SLOW = 2, C_DOUBT = 3, C_PROVED = 4, C_PROVE_LEFT = 5, C_LIVE = 6,
       C_BLOCKS = 7, C_SPAN_TOTAL = 8, C_OPS = 9, C_LAST_RESULT = 10, C_ACTIVE = 11, C_SLOW_MALLOC = 12,
       C_SLOW_FREE = 13, C_LAST_DOUBT = 14, C_READ_ERRORS = 15 };

typedef struct { uint32_t base, size; } Block;

typedef struct NA {
    uint32_t abi, record_size;
    uint32_t base, size, slots;
    SRWLOCK lock;
    uint32_t *count1;            /* per 16-byte slot: live count + 1 at an allocation start, else 0 */
    uint32_t *span;              /* per 16-byte slot: span of the allocation starting there, else 0 */
    uint32_t *strings;           /* the compiled bridge's string table (StringHeapMirror counts), same meaning */
    Block *blocks;
    uint32_t nblocks, capacity;
    uint64_t live, span_total, ops;
    /* the hook */
    volatile LONG active;
    RegBatch read_batch;
    RegWrite reg_write;
    int reg_r0, reg_lr, reg_pc;
    uint32_t malloc_stub, free_stub;
    CodeHook slow;               /* the game's own Python import hook (the bridge's fallback) */
    DoubtHook doubt;             /* Python: a doubt about the engine; switches the module off */
    /* the first calls are cross-checked with the engine's own registers */
    volatile LONG prove;
    GetRegs get_regs;
    void *cpu;
    volatile uint64_t *hits;     /* dispatcher.hits */
    BridgeCounter bridge_counter;
    void *bridge;
    int have_last;
    uint32_t last_address, last_result, last_arg, last_link;
    uint64_t last_hits, last_falls;
    int last_doubt;
    uint64_t n_malloc, n_free, n_slow, n_doubt, n_proved, n_slow_malloc, n_slow_free, n_read_errors;
} NA;

API uint32_t na_abi(void) { return NA_ABI; }
API uint32_t na_record_size(void) { return (uint32_t)sizeof(NA); }

static void *table(uint32_t slots) {
    return VirtualAlloc(NULL, (SIZE_T)slots * 4u, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);   /* zero pages */
}

API NA *na_create(uint32_t base, uint32_t size) {
    NA *h;
    if (!base || (base & 15u) || !size || (size & 15u) || (uint64_t)base + size > 0x100000000ull) return NULL;
    h = (NA *)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(NA));
    if (!h) return NULL;
    h->abi = NA_ABI; h->record_size = (uint32_t)sizeof(NA);
    h->base = base; h->size = size; h->slots = size >> 4;
    InitializeSRWLock(&h->lock);
    h->count1 = (uint32_t *)table(h->slots);
    h->span = (uint32_t *)table(h->slots);
    h->capacity = 64;
    h->blocks = (Block *)HeapAlloc(GetProcessHeap(), 0, h->capacity * sizeof(Block));
    if (!h->count1 || !h->span || !h->blocks) {
        if (h->count1) VirtualFree(h->count1, 0, MEM_RELEASE);
        if (h->span) VirtualFree(h->span, 0, MEM_RELEASE);
        if (h->blocks) HeapFree(GetProcessHeap(), 0, h->blocks);
        HeapFree(GetProcessHeap(), 0, h);
        return NULL;
    }
    h->blocks[0].base = base; h->blocks[0].size = size; h->nblocks = 1;
    return h;
}

/* Only for tests: the module never destroys a record a hook row may still point at. */
API void na_destroy(NA *h) {
    if (!h) return;
    VirtualFree(h->count1, 0, MEM_RELEASE);
    VirtualFree(h->span, 0, MEM_RELEASE);
    HeapFree(GetProcessHeap(), 0, h->blocks);
    HeapFree(GetProcessHeap(), 0, h);
}

static int room(NA *h, uint32_t wanted) {
    Block *grown;
    uint32_t capacity;
    if (wanted <= h->capacity) return 1;
    capacity = h->capacity;
    while (capacity < wanted) {
        if (capacity > 0x7fffffffu / sizeof(Block)) return 0;
        capacity *= 2;
    }
    grown = (Block *)HeapReAlloc(GetProcessHeap(), 0, h->blocks, capacity * sizeof(Block));
    if (!grown) return 0;
    h->blocks = grown; h->capacity = capacity;
    return 1;
}

static void mark(NA *h, uint32_t slot, uint32_t count1, uint32_t span) {
    h->count1[slot] = count1;
    h->span[slot] = span;
    if (h->strings) h->strings[slot] = count1;
}

/* GuestHeap.malloc: the caller has checked 0 <= count <= 0xffffffff. Returns 0 when nothing fits (no change). */
static uint32_t heap_malloc(NA *h, uint32_t count) {
    uint64_t span = ((uint64_t)(count ? count : 1) + 15u) & ~(uint64_t)15u;
    uint32_t i, pointer;
    Block *b;
    for (i = 0; i < h->nblocks; ++i) {
        b = &h->blocks[i];
        if (b->size < span) continue;
        pointer = b->base;
        if (b->size == span) {
            memmove(b, b + 1, (size_t)(h->nblocks - i - 1) * sizeof(Block));
            --h->nblocks;
        } else {
            b->base += (uint32_t)span;
            b->size -= (uint32_t)span;
        }
        mark(h, (pointer - h->base) >> 4, count + 1u, (uint32_t)span);
        ++h->live; h->span_total += span; ++h->ops;
        return pointer;
    }
    return 0;
}

/* The slot of a live allocation that starts at pointer, or -1. */
static int64_t live_slot(const NA *h, uint32_t pointer) {
    uint32_t offset = pointer - h->base;
    if (pointer < h->base || offset >= h->size || (offset & 15u)) return -1;
    return h->count1[offset >> 4] ? (int64_t)(offset >> 4) : -1;
}

/* GuestHeap.free: 0 done (also for 0), -1 not a live allocation (nothing changed), -2 no memory for the list. */
static int heap_free(NA *h, uint32_t pointer) {
    int64_t slot;
    uint32_t lo, hi, mid, index, start;
    uint64_t span;
    if (!pointer) return 0;
    slot = live_slot(h, pointer);
    if (slot < 0) return -1;
    if (!room(h, h->nblocks + 1)) return -2;
    span = h->span[slot];
    mark(h, (uint32_t)slot, 0, 0);
    --h->live; h->span_total -= span; ++h->ops;
    lo = 0; hi = h->nblocks;                           /* bisect_left(blocks, (pointer, 0)) */
    while (lo < hi) {
        mid = lo + (hi - lo) / 2;
        if (h->blocks[mid].base < pointer) lo = mid + 1; else hi = mid;
    }
    index = lo; start = pointer;
    if (index && (uint64_t)h->blocks[index - 1].base + h->blocks[index - 1].size == pointer) {
        --index;
        start = h->blocks[index].base;
        span += h->blocks[index].size;
        memmove(&h->blocks[index], &h->blocks[index + 1], (size_t)(h->nblocks - index - 1) * sizeof(Block));
        --h->nblocks;
    }
    if (index < h->nblocks && (uint64_t)start + span == h->blocks[index].base) {
        span += h->blocks[index].size;
        memmove(&h->blocks[index], &h->blocks[index + 1], (size_t)(h->nblocks - index - 1) * sizeof(Block));
        --h->nblocks;
    }
    memmove(&h->blocks[index + 1], &h->blocks[index], (size_t)(h->nblocks - index) * sizeof(Block));
    h->blocks[index].base = start; h->blocks[index].size = (uint32_t)span;
    ++h->nblocks;
    return 0;
}

API uint32_t na_malloc(NA *h, uint32_t count) {
    uint32_t pointer;
    AcquireSRWLockExclusive(&h->lock);
    pointer = heap_malloc(h, count);
    ReleaseSRWLockExclusive(&h->lock);
    return pointer;
}

API int na_free(NA *h, uint32_t pointer) {
    int result;
    AcquireSRWLockExclusive(&h->lock);
    result = heap_free(h, pointer);
    ReleaseSRWLockExclusive(&h->lock);
    return result;
}

/* GuestHeap.realloc's in-place branch: live[pointer] = (count, span) when 0 < count <= span. 0 done, -1 refused. */
API int na_set_count(NA *h, uint32_t pointer, uint32_t count) {
    int64_t slot;
    int result = -1;
    AcquireSRWLockExclusive(&h->lock);
    slot = live_slot(h, pointer);
    if (slot >= 0 && count && count <= h->span[slot]) {
        mark(h, (uint32_t)slot, count + 1u, h->span[slot]);
        ++h->ops;
        result = 0;
    }
    ReleaseSRWLockExclusive(&h->lock);
    return result;
}

/* 1 and (count, span) for a live allocation start, else 0. */
API int na_live_get(NA *h, uint32_t pointer, uint32_t *count, uint32_t *span) {
    int64_t slot;
    int result = 0;
    AcquireSRWLockShared(&h->lock);
    slot = live_slot(h, pointer);
    if (slot >= 0) { *count = h->count1[slot] - 1u; *span = h->span[slot]; result = 1; }
    ReleaseSRWLockShared(&h->lock);
    return result;
}

API uint32_t *na_count_table(NA *h) { return h->count1; }
API uint32_t *na_span_table(NA *h) { return h->span; }

/* Copies up to max blocks as (base, size) pairs; returns the number of blocks there are. */
API uint32_t na_free_list(NA *h, uint32_t *out, uint32_t max) {
    uint32_t n;
    AcquireSRWLockShared(&h->lock);
    n = h->nblocks;
    if (out) memcpy(out, h->blocks, (size_t)(n < max ? n : max) * sizeof(Block));
    ReleaseSRWLockShared(&h->lock);
    return n;
}

/* Walks the heap in address order: free blocks and live spans tile it exactly (GuestHeap keeps that property).
   Writes up to max live allocations as (pointer, count, span) triples; returns the number of live allocations
   found, or 0xffffffff when the heap is not tiled exactly (a gap, an overlap, a bad span). */
static uint32_t walk(NA *h, uint32_t *out, uint32_t max) {
    uint64_t cursor = h->base, end = (uint64_t)h->base + h->size;
    uint32_t next = 0, found = 0, slot;
    while (cursor < end) {
        if (next < h->nblocks && h->blocks[next].base == cursor) {
            cursor += h->blocks[next].size;
            ++next;
            continue;
        }
        if (next < h->nblocks && h->blocks[next].base < cursor) return 0xffffffffu;
        slot = (uint32_t)((cursor - h->base) >> 4);
        if (!h->count1[slot] || !h->span[slot] || (h->span[slot] & 15u) || h->count1[slot] - 1u > h->span[slot])
            return 0xffffffffu;
        if (out && found < max) {
            out[3 * found] = (uint32_t)cursor; out[3 * found + 1] = h->count1[slot] - 1u; out[3 * found + 2] = h->span[slot];
        }
        ++found;
        cursor += h->span[slot];
    }
    if (cursor != end || next != h->nblocks) return 0xffffffffu;
    return found;
}

API uint32_t na_live_list(NA *h, uint32_t *out, uint32_t max) {
    uint32_t n;
    AcquireSRWLockShared(&h->lock);
    n = walk(h, out, max);
    ReleaseSRWLockShared(&h->lock);
    return n;
}

/* Checks. Returns 0 when everything holds, else a number naming the first thing that does not:
   cheap (full = 0): 1 a block outside the heap, 2 a block of size 0 or not a multiple of 16, 3 blocks not sorted,
   4 two blocks touch (not merged), 5 free + live spans != heap size;
   full = 1 also: 6 the heap is not tiled exactly by free blocks and live spans, 7 the walk or a count of the whole
   two tables finds another number of live allocations than the running count; full = 2 also: 8 the string table differs from the live table. */
API int na_check(NA *h, int full) {
    uint64_t total = 0, end = (uint64_t)h->base + h->size;
    uint32_t i, found;
    int result = 0;
    AcquireSRWLockShared(&h->lock);
    for (i = 0; i < h->nblocks && !result; ++i) {
        const Block *b = &h->blocks[i];
        if (b->base < h->base || (uint64_t)b->base + b->size > end) result = 1;
        else if (!b->size || (b->size & 15u) || (b->base & 15u)) result = 2;
        else if (i && h->blocks[i - 1].base >= b->base) result = 3;
        else if (i && (uint64_t)h->blocks[i - 1].base + h->blocks[i - 1].size >= b->base) result = 4;
        total += b->size;
    }
    if (!result && total + h->span_total != h->size) result = 5;
    if (!result && full) {
        found = walk(h, NULL, 0);
        if (found == 0xffffffffu) result = 6;
        else if (found != h->live) result = 7;
        else {                                         /* no stray entry anywhere in the two tables */
            uint64_t counted = 0, spans = 0;
            for (i = 0; i < h->slots; ++i) { counted += h->count1[i] != 0; spans += h->span[i] != 0; }
            if (counted != h->live || spans != h->live) result = 7;
        }
    }
    if (!result && full >= 2 && h->strings && memcmp(h->strings, h->count1, (size_t)h->slots * 4u)) result = 8;
    ReleaseSRWLockShared(&h->lock);
    return result;
}

/* Replaces the whole state by a copy of the Python heap: pairs = free_blocks, triples = live (pointer, count,
   span). Returns 0, or a number when the copy is not a valid heap (then the record is empty and must not be used):
   1 no memory, 2 a block or live entry is out of place, 3 the copy fails na_check(full = 1). */
API int na_seed(NA *h, const uint32_t *pairs, uint32_t nblocks, const uint32_t *triples, uint32_t nlive) {
    uint32_t i, offset;
    int result = 0;
    AcquireSRWLockExclusive(&h->lock);
    memset(h->count1, 0, (size_t)h->slots * 4u);
    memset(h->span, 0, (size_t)h->slots * 4u);
    h->nblocks = 0; h->live = 0; h->span_total = 0; h->ops = 0;
    if (!room(h, nblocks ? nblocks : 1)) result = 1;
    for (i = 0; !result && i < nblocks; ++i) {
        h->blocks[i].base = pairs[2 * i]; h->blocks[i].size = pairs[2 * i + 1];
    }
    if (!result) h->nblocks = nblocks;
    for (i = 0; !result && i < nlive; ++i) {
        offset = triples[3 * i] - h->base;
        if (triples[3 * i] < h->base || offset >= h->size || (offset & 15u) || h->count1[offset >> 4]
                || triples[3 * i + 1] == 0xffffffffu) { result = 2; break; }
        h->count1[offset >> 4] = triples[3 * i + 1] + 1u;
        h->span[offset >> 4] = triples[3 * i + 2];
        ++h->live; h->span_total += triples[3 * i + 2];
    }
    ReleaseSRWLockExclusive(&h->lock);
    if (!result && na_check(h, 1)) result = 3;
    if (result) {
        AcquireSRWLockExclusive(&h->lock);
        memset(h->count1, 0, (size_t)h->slots * 4u);
        memset(h->span, 0, (size_t)h->slots * 4u);
        h->nblocks = 0; h->live = 0; h->span_total = 0;
        ReleaseSRWLockExclusive(&h->lock);
    }
    return result;
}

/* 0 when table (slots words) equals the live table count+1 words, else 1 + the first slot that differs. */
API uint64_t na_compare_table(NA *h, const uint32_t *table) {
    uint32_t i;
    uint64_t result = 0;
    AcquireSRWLockShared(&h->lock);
    if (memcmp(table, h->count1, (size_t)h->slots * 4u))
        for (i = 0; i < h->slots; ++i) if (table[i] != h->count1[i]) { result = (uint64_t)i + 1u; break; }
    ReleaseSRWLockShared(&h->lock);
    return result;
}

/* From now on every change is also written to this table (NULL: none). The caller has made it equal first. */
API void na_set_strings(NA *h, uint32_t *strings) {
    AcquireSRWLockExclusive(&h->lock);
    h->strings = strings;
    ReleaseSRWLockExclusive(&h->lock);
}

/* ------------------------------------------------------------------------------------------------- the hook */

API int na_bind(NA *h, RegBatch read_batch, RegWrite reg_write, int reg_r0, int reg_lr, int reg_pc,
                uint32_t malloc_stub, uint32_t free_stub, CodeHook slow, DoubtHook doubt) {
    if (!read_batch || !reg_write || !slow || !doubt || malloc_stub == free_stub) return -1;
    h->read_batch = read_batch; h->reg_write = reg_write;
    h->reg_r0 = reg_r0; h->reg_lr = reg_lr; h->reg_pc = reg_pc;
    h->malloc_stub = malloc_stub; h->free_stub = free_stub;
    h->slow = slow; h->doubt = doubt;
    return 0;
}

API int na_prove(NA *h, LONG calls, GetRegs get_regs, void *cpu, volatile uint64_t *hits,
                 BridgeCounter bridge_counter, void *bridge) {
    if (calls && (!get_regs || !cpu || !hits || !bridge_counter || !bridge)) return -1;
    h->get_regs = get_regs; h->cpu = cpu; h->hits = hits;
    h->bridge_counter = bridge_counter; h->bridge = bridge;
    h->have_last = 0;
    InterlockedExchange(&h->prove, calls);
    return 0;
}

API void na_set_active(NA *h, int active) { InterlockedExchange(&h->active, active ? 1 : 0); }

API uint64_t na_counter(NA *h, unsigned which) {
    switch (which) {
    case C_MALLOC: return h->n_malloc;
    case C_FREE: return h->n_free;
    case C_SLOW: return h->n_slow;
    case C_DOUBT: return h->n_doubt;
    case C_PROVED: return h->n_proved;
    case C_PROVE_LEFT: return (uint64_t)(h->prove < 0 ? 0 : h->prove);
    case C_LIVE: return h->live;
    case C_BLOCKS: return h->nblocks;
    case C_SPAN_TOTAL: return h->span_total;
    case C_OPS: return h->ops;
    case C_LAST_RESULT: return h->last_result;
    case C_ACTIVE: return (uint64_t)h->active;
    case C_SLOW_MALLOC: return h->n_slow_malloc;
    case C_SLOW_FREE: return h->n_slow_free;
    case C_LAST_DOUBT: return (uint64_t)h->last_doubt;
    case C_READ_ERRORS: return h->n_read_errors;
    default: return 0;
    }
}

static void to_python(NA *h, void *uc, uint64_t address, uint32_t size) {
    ++h->n_slow;
    h->slow(uc, address, size, NULL);
}

static void doubt(NA *h, int code, uint64_t address, uint32_t size) {
    InterlockedExchange(&h->active, 0);
    ++h->n_doubt;
    h->last_doubt = code;
    h->doubt(code, address, size);
}

/* The engine's own registers must be the ones Unicorn was given, and the result of the call before must have
   reached the engine: a lost result leaves the engine on the same stub with the same LR and R0 (the argument, or
   the result when only PC was lost), one dispatcher hit
   and one bridge fallback later (as nemo_local_fastcalls.py tells it). 0 = fine. */
static int prove_call(NA *h, uint32_t address, uint32_t r0, uint32_t lr) {
    uint32_t regs[16];
    uint64_t hits = *h->hits, falls = h->bridge_counter(h->bridge, 2);
    if (h->have_last && address == h->last_address && (r0 == h->last_arg || r0 == h->last_result)
        && lr == h->last_link
        && hits == h->last_hits + 1u && falls == h->last_falls + 1u)
        return DOUBT_LOST;
    h->get_regs(h->cpu, regs);
    if (regs[0] != r0 || regs[14] != lr || (regs[15] & ~1u) != address) return DOUBT_MISMATCH;
    h->have_last = 1; h->last_address = address; h->last_hits = hits; h->last_falls = falls;
    h->last_arg = r0; h->last_link = lr;
    --h->prove; ++h->n_proved;
    return 0;
}

API void na_hook(void *uc, uint64_t address, uint32_t size, void *data) {
    NA *h = (NA *)data;
    uint64_t in[2] = {0, 0}, value;
    void *in_pointers[2];
    int ids[2], code, status, is_malloc;
    uint32_t argument, link, result;
    if (!h->active) { to_python(h, uc, address, size); return; }
    is_malloc = address == h->malloc_stub;
    if (!is_malloc && address != h->free_stub) { to_python(h, uc, address, size); return; }
    ids[0] = h->reg_r0; ids[1] = h->reg_lr;
    in_pointers[0] = &in[0]; in_pointers[1] = &in[1];
    if (h->read_batch(uc, ids, in_pointers, 2)) { ++h->n_read_errors; to_python(h, uc, address, size); return; }
    argument = (uint32_t)in[0]; link = (uint32_t)in[1];
    if (h->prove > 0) {
        code = prove_call(h, (uint32_t)address, argument, link);
        if (code) { doubt(h, code, address, size); return; }
    }
    AcquireSRWLockExclusive(&h->lock);
    if (is_malloc) {
        result = heap_malloc(h, argument);
        status = result ? 0 : 1;
    } else {
        status = heap_free(h, argument);
        result = 0;
    }
    ReleaseSRWLockExclusive(&h->lock);
    if (status == -2) { doubt(h, DOUBT_INTERNAL, address, size); return; }
    if (status) {                      /* nothing was changed: the old road does the call and its errno/error */
        if (is_malloc) ++h->n_slow_malloc; else ++h->n_slow_free;
        h->last_result = 0;            /* what the old road answers here: a failed malloc gives 0 */
        to_python(h, uc, address, size);
        return;
    }
    if (is_malloc) ++h->n_malloc; else ++h->n_free;
    h->last_result = result;
    /* R0, then PC from LR, one write each, as ImportRegisterIO.return_value and nemo_hook do */
    value = result;
    if (h->reg_write(uc, h->reg_r0, &value)) { doubt(h, DOUBT_WRITE, address, size); return; }
    value = link;
    if (h->reg_write(uc, h->reg_pc, &value)) doubt(h, DOUBT_WRITE, address, size);
}
