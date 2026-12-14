#pragma once
#include <Arduino.h>
#include <stdint.h>
#include <string.h>

struct PwState {
    uint64_t id=0;
    char tag[24]={};
    char status[12]={};
    uint8_t pending=0;
};

namespace pwjournal {
// Reserved tail of sector 5. Never erase this sector: it also contains code.
constexpr uint32_t first=0x0803C000u, limit=0x08040000u;
constexpr uint32_t magic=0x31574A50u, commit=0xC01351A5u;
struct Record { uint32_t w[16]; };
static_assert(sizeof(Record)==64 && (limit-first)%sizeof(Record)==0, "journal layout");

inline uint32_t crc(const Record& r) {
    uint32_t v=0xFFFFFFFFu;
    for (unsigned i=0; i<14; ++i) {
        v ^= r.w[i];
        for (unsigned bit=0; bit<32; ++bit)
            v=(v>>1)^((v&1u) ? 0xEDB88320u : 0u);
    }
    return ~v;
}
inline bool readSlot(uint32_t addr, Record& r) {
    const volatile uint32_t* src=reinterpret_cast<const volatile uint32_t*>(uintptr_t(addr));
    bool used=false;
    for (unsigned i=0; i<16; ++i) {
        r.w[i]=src[i];
        used |= r.w[i]!=0xFFFFFFFFu;
    }
    return used;
}
inline bool writeSlot(uint32_t addr, const Record& r) {
    Record check;
    if (addr<first || addr>=limit || (addr-first)%sizeof(Record) || readSlot(addr,check))
        return false;
    if (HAL_FLASH_Unlock()!=HAL_OK) return false;
    // Flash reads done during the scan may have cached the erased bytes.
    const bool cached=(FLASH->ACR & FLASH_ACR_DCEN)!=0;
    if (cached) {
        __HAL_FLASH_DATA_CACHE_DISABLE();
        __HAL_FLASH_DATA_CACHE_RESET();
    }
    bool ok=true;
    for (unsigned i=0; i<16; ++i) {
        // The last word is the commit marker. Verify each preceding word first.
        const uint32_t a=addr+i*4u;
        if (r.w[i]==0xFFFFFFFFu) continue;
        if (HAL_FLASH_Program(FLASH_TYPEPROGRAM_WORD,a,r.w[i])!=HAL_OK ||
            *reinterpret_cast<const volatile uint32_t*>(uintptr_t(a))!=r.w[i]) {
            ok=false;
            break;
        }
    }
    if (HAL_FLASH_Lock()!=HAL_OK) ok=false;
    if (cached) __HAL_FLASH_DATA_CACHE_ENABLE();
    return ok && readSlot(addr,check) && !memcmp(&r,&check,sizeof(r));
}
} // namespace pwjournal

inline bool pwLoad(PwState& out) {
    using namespace pwjournal;
    Record r;
    for (uint32_t pos=limit; pos>first;) {
        pos-=sizeof(Record);
        if (!readSlot(pos,r) || r.w[15]!=commit || r.w[0]!=magic ||
            r.w[1]!=pos || r.w[14]!=crc(r) || r.w[13]>255u) continue;
        PwState s;
        memcpy(&s.id,&r.w[2],sizeof(s.id));
        memcpy(s.tag,&r.w[4],sizeof(s.tag));
        memcpy(s.status,&r.w[10],sizeof(s.status));
        s.pending=uint8_t(r.w[13]);
        if (!memchr(s.tag,0,sizeof(s.tag)) || !memchr(s.status,0,sizeof(s.status))) continue;
        out=s;
        return true;
    }
    return false;
}

inline bool pwSave(const PwState& s) {
    using namespace pwjournal;
    if (!memchr(s.tag,0,sizeof(s.tag)) || !memchr(s.status,0,sizeof(s.status))) return false;
    Record r={};
    uint32_t next=first;
    // A torn record, foreign bytes, or a hole below the high-water mark is spent.
    for (uint32_t pos=limit; pos>first;) {
        pos-=sizeof(Record);
        if (readSlot(pos,r)) { next=pos+sizeof(Record); break; }
    }
    if (next>=limit) return false;
    memset(&r,0,sizeof(r));
    r.w[0]=magic;
    r.w[1]=next;
    memcpy(&r.w[2],&s.id,sizeof(s.id));
    memcpy(&r.w[4],s.tag,strlen(s.tag));
    memcpy(&r.w[10],s.status,strlen(s.status));
    r.w[13]=s.pending;
    r.w[14]=crc(r);
    r.w[15]=commit;
    return writeSlot(next,r);
}
