#include "../native/a2_slot.hpp"
#include <cassert>
#include <stdexcept>

template<class Action>
void must_fail(Action action) {
    try { action(); } catch (const std::exception&) { return; }
    throw std::logic_error("unsafe transition accepted");
}

int main() {
    using namespace edge_engram;
    Slot s(0), other(1);
    int signals = 0;
    auto submit = [&](Ticket) { ++signals; return true; };
    auto a = s.reserve();
    must_fail([&] { s.reserve(); });
    must_fail([&] { s.release(a, submit); });
    auto b = other.reserve();
    must_fail([&] { s.staged(b); });
    s.staged(a);
    s.release(a, submit);
    must_fail([&] { s.release(a, submit); });
    must_fail([&] { s.reclaim(a, true, false); });
    s.reclaim(a, true, true);
    auto c = s.reserve();
    assert(c.generation > a.generation);
    must_fail([&] { s.staged(a); });
    s.cancel(c);
    must_fail([&] { s.staged(c); });
    must_fail([&] { s.release(c, submit); });
    must_fail([&] { s.reclaim(c, false, true); });
    s.reclaim(c, true, true);
    auto d = s.reserve();
    s.staged(d);
    must_fail([&] { s.release(d, [](Ticket) {return false;}); });
    must_fail([&] { s.reserve(); });
    s.reclaim(d, true, true);
    other.cancel(b);
    other.reclaim(b, true, true);
    assert(signals == 1);
}
