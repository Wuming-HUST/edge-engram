#pragma once
// Host control plane for a single TP rank. No ACL calls or implicit device fences.
// A separate, preallocated device buffer and completion events belong to each slot.
#include <cstddef>
#include <cstdint>
#include <limits>
#include <mutex>
#include <stdexcept>

namespace edge_engram {
struct Ticket {
    std::size_t slot;
    std::uint64_t generation;
};

class Slot {
    enum class State { free, filling, staged, released, draining };
    const std::size_t id_;
    std::mutex mutex_;
    std::uint64_t generation_ = 0;
    State state_ = State::free;

    void expect(Ticket t, State state) const {
        if (id_ != t.slot || generation_ != t.generation || state_ != state)
            throw std::logic_error("A2 stale ticket or unexpected state");
    }

public:
    explicit Slot(std::size_t id) : id_(id) {}

    // Scheduler chooses a free slot. Backpressure is recorded by the caller.
    Ticket reserve() {
        std::lock_guard<std::mutex> guard(mutex_);
        if (state_ != State::free) throw std::logic_error("A2 slot busy");
        if (generation_ == std::numeric_limits<std::uint64_t>::max())
            throw std::overflow_error("A2 generation exhausted");
        state_ = State::filling;
        return {id_, ++generation_};
    }

    // Last necessary row and transfer have been confirmed by the backend.
    void staged(Ticket t) {
        std::lock_guard<std::mutex> guard(mutex_);
        expect(t, State::filling);
        state_ = State::staged;
    }

    // Serialise cancellation against enqueue of the gate signal. Callback must
    // enqueue only, never block or call back into this slot. Device time is
    // collected separately. A partial enqueue or failure requires draining.
    template<class Enqueue>
    void release(Ticket t, Enqueue enqueue) {
        std::lock_guard<std::mutex> guard(mutex_);
        expect(t, State::staged);
        state_ = State::draining;
        if (!enqueue(t)) throw std::runtime_error("A2 signal enqueue failed");
        state_ = State::released;
    }

    // Mark quarantined. Abort/drain any waiters out of band, never publish
    // an unfilled slot. Reclamation still needs the backend's completion proof.
    void cancel(Ticket t) {
        std::lock_guard<std::mutex> guard(mutex_);
        if (state_ == State::free) throw std::logic_error("A2 already free");
        expect(t, state_);
        state_ = State::draining;
    }

    void reclaim(Ticket t, bool producer_done, bool consumer_done) {
        std::lock_guard<std::mutex> guard(mutex_);
        expect(t, state_ == State::draining ? State::draining : State::released);
        if (!producer_done || !consumer_done) throw std::logic_error("A2 not drained");
        state_ = State::free;
    }
};
}  // namespace edge_engram
