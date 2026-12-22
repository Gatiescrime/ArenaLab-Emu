// Copyright 2026 ArenaLab contributors
// SPDX-License-Identifier: Apache-2.0

#include "ArenaEmuMappedEvents.h"
#include "EventWaiter.cpp"

#include <cassert>
#include <chrono>
#include <cstdio>
#include <thread>
#include <type_traits>

using arenaemu::MappedEvents;
using android::emulation::control::EventWaiter;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;

namespace {
void (*sensorCallback)(void*) = nullptr;
void* sensorContext = nullptr;

void addSensor(void (*callback)(void*), void* context) {
    assert(!sensorCallback && !sensorContext);
    sensorCallback = callback;
    sensorContext = context;
}

void removeSensor(void* context) {
    assert(sensorCallback && sensorContext == context);
    sensorCallback = nullptr;
    sensorContext = nullptr;
}

void changed() { sensorCallback(sensorContext); }

template <class Func>
double micros(Func work) {
    const auto start = Clock::now();
    work();
    return std::chrono::duration<double, std::micro>(Clock::now() - start).count();
}

void exercise() {
    MappedEvents events(addSensor, removeSensor);
    assert(sensorContext == &events);

    // Empty initial screen, then an idle retry after a failed capture.
    const auto initial = micros([&] {
        auto batch = events.next(125ms);
        assert(!batch.frames && !batch.sensors);
    });
    const auto idle = micros([&] {
        auto batch = events.next(10ms);
        assert(!batch.frames && !batch.sensors);
    });
    assert(idle >= 9000.0);

    // An orientation update can be the sole reason to capture again.
    std::thread trigger([] {
        std::this_thread::sleep_for(2ms);
        changed();
    });
    const auto sensor = events.next(5s);
    trigger.join();
    assert(sensor.sensors && !sensor.frames);

    changed();
    events.onFrame();
    changed();
    events.onFrame();
    auto coalesced = events.next(0ms);
    assert(coalesced.frames == 2 && coalesced.sensors);
    auto drained = events.next(0ms);
    assert(!drained.frames && !drained.sensors);

    // Synthetic cost only. Neither gRPC nor the renderer is exercised here.
    EventWaiter frameWaiter;
    EventWaiter sensorWaiter;
    const auto baseline = micros([&] { assert(frameWaiter.next(125ms) == 0); });
    constexpr int cycles = 1024;
    const auto oldCost = micros([&] {
        for (int i = 0; i < cycles; ++i) {
            frameWaiter.newEvent();
            assert(frameWaiter.next(125ms) == 1);
            assert(sensorWaiter.next(0ms) == 0);
        }
    });
    const auto newCost = micros([&] {
        for (int i = 0; i < cycles; ++i) {
            events.onFrame();
            auto batch = events.next(125ms);
            assert(batch.frames == 1 && !batch.sensors);
        }
    });
    std::printf("Synthetic only, startup us old=%.2f new=%.2f; "
                "ready frame us/cycle old=%.3f new=%.3f (%d cycles)\n",
                baseline, initial, oldCost / cycles, newCost / cycles, cycles);

    constexpr std::uint64_t count = 20000;
    auto producer = [&] {
        for (std::uint64_t i = 0; i < count; ++i) events.onFrame();
    };
    std::thread a(producer), b(producer);
    std::thread sensors([] {
        for (int i = 0; i < 500; ++i) changed();
    });
    std::uint64_t frames = 0;
    bool sawSensor = false;
    const auto deadline = Clock::now() + 10s;
    while ((frames < 2 * count || !sawSensor) && Clock::now() < deadline) {
        auto batch = events.next(100ms);
        frames += batch.frames;
        sawSensor = sawSensor || batch.sensors;
    }
    a.join();
    b.join();
    sensors.join();
    assert(frames == 2 * count && sawSensor);
    assert(!events.next(0ms).frames);
}
}  // namespace

int main() {
    static_assert(!std::is_copy_constructible_v<MappedEvents>);
    exercise();
    assert(!sensorContext && !sensorCallback);
    MappedEvents nextStream(addSensor, removeSensor);
    nextStream.onFrame();
    assert(nextStream.next(125ms).frames == 1);
}
