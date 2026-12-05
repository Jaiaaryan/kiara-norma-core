#!/usr/bin/env python3
"""Blink relay 1 on the Pimoroni Automation HAT.

Spec: relay 1 switches once per second (1 s on, 1 s off).
"""
import time

import automationhat

# Relay 1 has to switch once per second, so one full on/off cycle takes 2 s.
CYCLE_S = 2.0

while True:
    automationhat.relay.one.toggle()
    time.sleep(CYCLE_S)
