#pragma once
#include <assert.h>
#include <stdint.h>
#include <deque>
#include <sstream>
#include <string>

static uint32_t nowMs = 0, ticks = 0;
inline uint32_t millis() { return nowMs; }
inline void delay(uint32_t ms) { nowMs += ms; }
inline void uiTick() { ++ticks; }

struct Console {
    std::ostringstream log;
    template<class T> void print(T x) { log << x; }
    template<class T> void println(T x) { log << x << '\n'; }
};
static Console Serial;

// Replies become readable only when the entire expected request has arrived.
// An extra request (including an unplanned retry) fails the script.
class Modem {
    struct Step { std::string request, reply; };
    std::deque<Step> steps;
    std::string command, input;
    size_t cursor = 0;
    void exchange(const std::string &bytes) {
        assert(!available() && !steps.empty());
        assert(bytes == steps.front().request);
        input = steps.front().reply;
        cursor = 0;
        steps.pop_front();
    }
public:
    void expect(const std::string &request, const std::string &reply) {
        steps.push_back({request, reply});
    }
    void at(const std::string &request, const std::string &reply = "\r\nOK\r\n") {
        expect(request + '\r', reply);
    }
    size_t available() const { return input.size() - cursor; }
    int read() { return available() ? static_cast<unsigned char>(input[cursor++]) : -1; }
    void print(const char *text) { command += text; }
    size_t write(uint8_t c) {
        command += static_cast<char>(c);
        if (c == '\r') {
            exchange(command);
            command.clear();
        }
        return 1;
    }
    size_t write(const uint8_t *bytes, size_t count) {
        assert(command.empty());
        exchange(std::string(reinterpret_cast<const char *>(bytes), count));
        return count;
    }
    bool done() const { return steps.empty() && command.empty() && !available(); }
};
static Modem cell;
