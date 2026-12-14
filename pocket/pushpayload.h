#pragma once
#include <stddef.h>
#include <string.h>

namespace pwwx {

inline bool validToken(const char *s) {
    if (!s) return false;
    size_t n = 0;
    for (; s[n]; ++n) {
        char c = s[n];
        if (n >= 48 || !((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                         (c >= '0' && c <= '9') || c == '-' || c == '_')) return false;
    }
    return n >= 16;
}

namespace detail {
// Consume one non-ASCII scalar. Reject truncated, overlong and surrogate encodings.
inline bool utf8(const char *&p) {
    unsigned lead = static_cast<unsigned char>(*p++);
    if (lead < 0xc2 || lead > 0xf4) return false;
    unsigned n = lead < 0xe0 ? 1 : lead < 0xf0 ? 2 : 3;
    unsigned b = static_cast<unsigned char>(*p);
    if ((lead == 0xe0 && b < 0xa0) || (lead == 0xed && b > 0x9f) ||
        (lead == 0xf0 && b < 0x90) || (lead == 0xf4 && b > 0x8f)) return false;
    while (n--) {
        if ((*p & 0xc0) != 0x80) return false;
        ++p;
    }
    return true;
}

struct Writer {
    char *p;
    size_t room;
    bool put(char c) {
        if (room < 2) return false;
        *p++ = c;
        --room;
        return true;
    }
    bool raw(const char *s) {
        while (*s) if (!put(*s++)) return false;
        return true;
    }
    bool escaped(const char *s) {
        const char hex[] = "0123456789abcdef";
        while (*s) {
            unsigned c = static_cast<unsigned char>(*s);
            if (c >= 128) {
                const char *start = s;
                if (!utf8(s)) return false;
                while (start < s) if (!put(*start++)) return false;
            } else if (c < 32) {
                if (!raw("\\u00") || !put(hex[c >> 4]) || !put(hex[c & 15])) return false;
                ++s;
            } else {
                if ((c == '"' || c == '\\') && !put('\\')) return false;
                if (!put(*s++)) return false;
            }
        }
        return true;
    }
};

// Validate the entire reply, including ignored values. Only one root code is allowed.
class Reply {
    const char *p;
    int code = -1;
    void ws() { while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') ++p; }
    bool take(char c) {
        if (*p != c) return false;
        ++p;
        return true;
    }
    bool literal(const char *s) {
        while (*s) if (!take(*s++)) return false;
        return true;
    }
    bool digit() const { return *p >= '0' && *p <= '9'; }
    bool digits() {
        if (!digit()) return false;
        do { ++p; } while (digit());
        return true;
    }
    bool number() {
        take('-');
        if (!take('0') && !digits()) return false;
        if (take('.') && !digits()) return false;
        if (take('e') || take('E')) {
            if (!take('-')) take('+');
            if (!digits()) return false;
        }
        return true;
    }
    bool hex4(unsigned &u) {
        u = 0;
        for (int i = 0; i < 4; ++i) {
            char c = *p;
            if (digit()) u = u * 16 + (c - '0');
            else if (c >= 'a' && c <= 'f') u = u * 16 + (c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') u = u * 16 + (c - 'A' + 10);
            else return false;
            ++p;
        }
        return true;
    }
    bool stringValue(bool *isCode = nullptr) {
        if (!take('"')) return false;
        const char *match = "code";
        while (!take('"')) {
            unsigned u = static_cast<unsigned char>(*p);
            if (u < 32) return false;
            if (u >= 128) {
                if (!utf8(p)) return false;
            } else if (take('\\')) {
                if (take('u')) {
                    if (!hex4(u)) return false;
                    if (u >= 0xd800 && u <= 0xdfff) {
                        unsigned low;
                        if (u >= 0xdc00 || !literal("\\u") || !hex4(low) ||
                            low < 0xdc00 || low > 0xdfff) return false;
                    }
                } else {
                    if (!*p || !strchr("\"\\/bfnrt", *p)) return false;
                    ++p; // No short escape decodes to a letter in "code".
                }
            } else ++p;
            if (match && *match && u == unsigned(*match)) ++match;
            else match = nullptr;
        }
        if (isCode) *isCode = match && !*match;
        return true;
    }
    bool readCode() {
        // PushPlus business codes use three decimal digits, including 900..999.
        if (code >= 0 || !digit() || *p == '0') return false;
        code = 0;
        for (int i = 0; i < 3; ++i) {
            if (!digit()) return false;
            code = code * 10 + (*p++ - '0');
        }
        return true; // The enclosing object requires a comma or '}' next.
    }
    bool value(unsigned depth) {
        if (depth > 12) return false;
        ws();
        switch (*p) {
        case '{': return object(depth);
        case '[':
            ++p;
            ws();
            if (take(']')) return true;
            do {
                if (!value(depth + 1)) return false;
                ws();
            } while (take(','));
            return take(']');
        case '"': return stringValue();
        case 't': return literal("true");
        case 'f': return literal("false");
        case 'n': return literal("null");
        default: return number();
        }
    }
    bool object(unsigned depth) {
        if (!take('{')) return false;
        ws();
        if (take('}')) return true;
        do {
            ws();
            bool key;
            if (!stringValue(&key)) return false;
            ws();
            if (!take(':')) return false;
            ws();
            if (depth == 0 && key) {
                if (!readCode()) return false;
            } else if (!value(depth + 1)) return false;
            ws();
        } while (take(','));
        return take('}');
    }
public:
    explicit Reply(const char *json) : p(json) {}
    int parse() {
        if (!p) return -1;
        ws();
        if (!object(0)) return -1;
        ws();
        return *p ? -1 : code;
    }
};
} // namespace detail

inline bool format(char *out, size_t cap, const char *token, int task,
                   const char *oldValue, const char *newValue) {
    if (!out || !cap) return false;
    out[0] = 0;
    if (!validToken(token) || task < -1 || task > 1) return false;
    if (task != -1 && (!oldValue || !*oldValue || !newValue || !*newValue)) return false;
    detail::Writer w = {out, cap};
    bool ok = w.raw("{\"token\":\"") && w.raw(token) &&
              w.raw("\",\"title\":\"口袋打工人\",\"content\":\"");
    if (task == -1) {
        ok = ok && w.raw("这是一条测试消息。收到后，请回到值班台开启变化提醒。");
    } else {
        ok = ok && w.raw(task == 0 ? "GitHub 系统状态有变化" : "Requests 最新版本有变化") &&
             w.raw("\\n之前  ") && w.escaped(oldValue) &&
             w.raw("\\n现在  ") && w.escaped(newValue);
    }
    if (!ok || !w.raw("\",\"channel\":\"clawbot\",\"template\":\"txt\"}")) {
        memset(out, 0, size_t(w.p - out));
        return false;
    }
    *w.p = 0;
    return true;
}

inline int parseCode(const char *json) { return detail::Reply(json).parse(); }
} // namespace pwwx
