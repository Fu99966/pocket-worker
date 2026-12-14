#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace pwparse {
class Reader {
    const char* p;
    const char* found = nullptr;
    uint64_t rid = 0;
    enum Scope { Other, StatusRoot, StatusValue, ReleaseRoot };
    void ws() { while (*p==' ' || *p=='\t' || *p=='\r' || *p=='\n') ++p; }
    bool take(char c) { if (*p!=c) return false; ++p; return true; }
    bool digit() const { return *p>='0' && *p<='9'; }
    bool literal(const char* s) {
        while (*s) if (!take(*s++)) return false;
        return true;
    }
    bool number() {
        take('-');
        if (!digit()) return false;
        if (!take('0')) while (digit()) ++p;
        if (take('.')) {
            if (!digit()) return false;
            while (digit()) ++p;
        }
        if (take('e') || take('E')) {
            if (!take('-')) take('+');
            if (!digit()) return false;
            while (digit()) ++p;
        }
        return true;
    }
    bool releaseId() {
        if (rid || !digit() || *p=='0') return false;
        while (digit()) {
            uint64_t d=static_cast<unsigned>(*p++-'0');
            if (rid>(UINT64_MAX-d)/10) return false;
            rid=rid*10+d;
        }
        return true;
    }
    // Skip arbitrary JSON strings, or decode an ASCII key / display field.
    bool stringValue(char* dst=nullptr, size_t cap=0, bool key=false) {
        if (!take('"')) return false;
        size_t n=0;
        while (!take('"')) {
            unsigned u=static_cast<unsigned char>(*p);
            if (u<32) return false;
            ++p;
            if (u=='\\') {
                if (!*p) return false;
                char esc=*p++;
                if (esc=='u') {
                    u=0;
                    for (unsigned j=0;j<4;++j) {
                        char x=*p;
                        if (digit()) u=u*16+unsigned(x-'0');
                        else if (x>='a' && x<='f') u=u*16+unsigned(x-'a'+10);
                        else if (x>='A' && x<='F') u=u*16+unsigned(x-'A'+10);
                        else return false;
                        ++p;
                    }
                } else if (esc=='"' || esc=='\\' || esc=='/') u=static_cast<unsigned>(esc);
                else if (strchr("bfnrt",esc)) u=0;
                else return false;
            }
            if (dst) {
                if (u<32 || u>126 || n+1>=cap) {
                    if (!key) return false;
                    dst[0]=0;
                    dst=nullptr; // unrelated key, still consume it completely
                } else dst[n++]=static_cast<char>(u);
            }
        }
        if (dst) dst[n]=0;
        return true;
    }
    bool value(unsigned depth) {
        ws();
        if (depth>16) return false;
        switch (*p) {
        case '{': return object(Other,depth);
        case '[':
            ++p; ws();
            if (take(']')) return true;
            do { if (!value(depth+1)) return false; ws(); } while (take(','));
            return take(']');
        case '"': return stringValue();
        case 't': return literal("true");
        case 'f': return literal("false");
        case 'n': return literal("null");
        default: return number();
        }
    }
    bool object(Scope scope,unsigned depth) {
        if (!take('{')) return false;
        ws();
        if (take('}')) return scope==Other;
        bool hasStatus=false;
        do {
            ws();
            char k[12]={};
            if (!stringValue(scope==Other ? nullptr : k,sizeof(k),true)) return false;
            ws(); if (!take(':')) return false; ws();
            if (scope==StatusRoot && !strcmp(k,"status")) {
                if (hasStatus || !object(StatusValue,depth+1)) return false;
                hasStatus=true;
            } else if ((scope==StatusValue && !strcmp(k,"indicator")) ||
                       (scope==ReleaseRoot && !strcmp(k,"tag_name"))) {
                if (found) return false;
                found=p;
                if (!stringValue()) return false;
            } else if (scope==ReleaseRoot && !strcmp(k,"id")) {
                if (!releaseId()) return false;
            } else if (!value(depth+1)) return false;
            ws();
        } while (take(','));
        return take('}');
    }
public:
    explicit Reader(const char* text):p(text) {}
    bool parse(char* out,size_t cap,uint64_t* id) {
        if (!p || !out || cap<2) return false;
        ws();
        if (!object(id ? ReleaseRoot : StatusRoot,0)) return false;
        ws();
        if (*p || !found || (id && !rid)) return false;
        p=found;
        if (!stringValue(out,cap) || !*out ||
            (!id && strcmp(out,"none") && strcmp(out,"minor") &&
             strcmp(out,"major") && strcmp(out,"critical") && strcmp(out,"maintenance"))) {
            out[0]=0;
            return false;
        }
        if (id) *id=rid;
        return true;
    }
};
} // namespace pwparse

inline bool pwStatus(const char* json,char* out,size_t cap) {
    return pwparse::Reader(json).parse(out,cap,nullptr);
}
inline bool pwRelease(const char* json,char* tag,size_t cap,uint64_t& id) {
    return pwparse::Reader(json).parse(tag,cap,&id);
}
