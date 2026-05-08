import bluetooth
import struct
import time
from machine import Pin, ADC
import neopixel
import _thread

# Configuration
LED_PIN = 0  # GPIO pin for LED strip data line
SOUND_PIN = 26  # GPIO pin for sound sensor (ADC0)
NUM_LEDS = 20  # Adjust based on your LED strip length
LED_BRIGHTNESS = 0.5  # 0.0 to 1.0

# MAX9814 Sound reactive settings (auto-gain sensor)
# With MAX9814, we look at VARIATION around baseline, not absolute values
BASELINE_SAMPLES = 50  # Number of samples to calculate baseline
SOUND_MULTIPLIER = 0.00003  # How much variation affects brightness (GREATLY REDUCED)
SOUND_SMOOTHING = 0.6  # Smoothing factor (0.0-1.0, higher = smoother)
NOISE_FLOOR = 5000  # Ignore variations below this level (GREATLY INCREASED to filter noise)
SOUND_COLOR_CHANGE_THRESHOLD = 0.5  # When sound level exceeds this, change to blue

# Initialize NeoPixel strip
np = neopixel.NeoPixel(Pin(LED_PIN), NUM_LEDS)

# Initialize sound sensor (ADC)
sound_sensor = ADC(Pin(SOUND_PIN))

# Global state
current_color = (255, 0, 0)  # Start with red
current_pattern = "solid"
is_on = True
brightness = LED_BRIGHTNESS
sound_reactive = False
smoothed_level = 0
sound_baseline = 63000  # Will be updated dynamically
debug_counter = 0  # For debug output

# BLE Setup
BLE_NAME = "PicoLED"
_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_WRITE = const(3)

# UUIDs for BLE service and characteristic
_LED_SERVICE_UUID = bluetooth.UUID('12345678-1234-5678-1234-56789abcdef0')
_LED_CHAR_UUID = bluetooth.UUID('12345678-1234-5678-1234-56789abcdef1')

class BLELEDController:
    def __init__(self, name):
        self.name = name
        self.ble = bluetooth.BLE()
        self.ble.active(True)
        self.ble.irq(self.ble_irq)
        self.register()
        self.advertise()
        
    def ble_irq(self, event, data):
        if event == _IRQ_CENTRAL_CONNECT:
            print("Device connected")
        elif event == _IRQ_CENTRAL_DISCONNECT:
            print("Device disconnected")
            self.advertise()
        elif event == _IRQ_GATTS_WRITE:
            buffer = self.ble.gatts_read(self.char_handle)
            self.handle_command(buffer)
            
    def register(self):
        # Register BLE service and characteristic
        LED_SERVICE = (
            _LED_SERVICE_UUID,
            ((_LED_CHAR_UUID, bluetooth.FLAG_READ | bluetooth.FLAG_WRITE),)
        )
        services = (LED_SERVICE,)
        ((self.char_handle,),) = self.ble.gatts_register_services(services)
        
    def advertise(self):
        name = bytes(self.name, 'utf-8')
        adv_data = bytearray(b'\x02\x01\x06') + bytearray((len(name) + 1, 0x09)) + name
        self.ble.gap_advertise(100000, adv_data)
        print(f"Advertising as {self.name}")
        
    def handle_command(self, data):
        global current_color, current_pattern, is_on, brightness, sound_reactive
        
        if len(data) == 0:
            return
            
        cmd = data[0]
        
        # Command format:
        # 0: Power (1 byte: 0=off, 1=on)
        # 1: Color (4 bytes: cmd, R, G, B)
        # 2: Brightness (2 bytes: cmd, value 0-100)
        # 3: Pattern (2 bytes: cmd, pattern_id)
        # 4: Sound Reactive (2 bytes: cmd, 0=off 1=on)
        
        if cmd == 0:  # Power
            is_on = data[1] == 1
            print(f"Power: {'ON' if is_on else 'OFF'}")
            
        elif cmd == 1 and len(data) >= 4:  # Color
            current_color = (data[1], data[2], data[3])
            current_pattern = "solid"
            print(f"Color set to RGB({data[1]}, {data[2]}, {data[3]})")
            
        elif cmd == 2 and len(data) >= 2:  # Brightness
            brightness = data[1] / 100.0
            print(f"Brightness: {brightness * 100}%")
            
        elif cmd == 3 and len(data) >= 2:  # Pattern
            patterns = ["solid", "rainbow", "fade", "chase"]
            if data[1] < len(patterns):
                current_pattern = patterns[data[1]]
                sound_reactive = False
                print(f"Pattern: {current_pattern}")
                
        elif cmd == 4 and len(data) >= 2:  # Sound Reactive Mode
            sound_reactive = data[1] == 1
            if sound_reactive:
                current_pattern = "sound"
                update_baseline()  # Recalculate baseline when enabling
            print(f"Sound Reactive: {'ON' if sound_reactive else 'OFF'}")

# MAX9814 specific sound detection
def update_baseline():
    """Calculate current baseline from recent readings"""
    global sound_baseline
    readings = []
    for _ in range(BASELINE_SAMPLES):
        readings.append(sound_sensor.read_u16())
        time.sleep(0.002)
    sound_baseline = sum(readings) / len(readings)
    print(f"New baseline: {int(sound_baseline)}")

def read_sound_level_max9814():
    """
    For MAX9814 with auto-gain:
    - Baseline stays around 63000
    - Look at deviation from baseline
    - Higher deviation = louder sound
    """
    global smoothed_level, sound_baseline, debug_counter
    
    # Read multiple fast samples
    samples = []
    for _ in range(20):
        samples.append(sound_sensor.read_u16())
    
    # Calculate peak-to-peak (variation)
    max_val = max(samples)
    min_val = min(samples)
    peak_to_peak = max_val - min_val
    
    # Also check deviation from baseline
    avg_val = sum(samples) / len(samples)
    deviation = abs(avg_val - sound_baseline)
    
    # Combine both metrics
    variation = max(peak_to_peak, deviation)
    
    # Subtract noise floor - only react to sounds above background
    variation = max(0, variation - NOISE_FLOOR)
    
    # DEBUG - print raw values every 50 calls
    debug_counter += 1
    if debug_counter % 50 == 0:
        print(f"P2P: {peak_to_peak} | Dev: {int(deviation)} | Var: {variation} | Baseline: {int(sound_baseline)}")
    
    # Convert to 0.0-1.0 range
    level = variation * SOUND_MULTIPLIER
    level = min(level, 1.0)
    level = max(level, 0.0)
    
    # Apply smoothing
    smoothed_level = (SOUND_SMOOTHING * smoothed_level) + ((1 - SOUND_SMOOTHING) * level)
    
    # Slowly adjust baseline over time
    sound_baseline = (sound_baseline * 0.99) + (avg_val * 0.01)
    
    return smoothed_level

# LED Pattern Functions
def apply_brightness(color, extra_multiplier=1.0):
    return tuple(int(c * brightness * extra_multiplier) for c in color)

def set_all(color):
    for i in range(NUM_LEDS):
        np[i] = color
    np.write()

def clear():
    for i in range(NUM_LEDS):
        np[i] = (0, 0, 0)
    np.write()

def rainbow_cycle(wait=0.02):
    for j in range(255):
        if not is_on or current_pattern != "rainbow":
            return
        for i in range(NUM_LEDS):
            pixel_index = (i * 256 // NUM_LEDS) + j
            color = wheel(pixel_index & 255)
            np[i] = apply_brightness(color)
        np.write()
        time.sleep(wait)

def wheel(pos):
    if pos < 85:
        return (pos * 3, 255 - pos * 3, 0)
    elif pos < 170:
        pos -= 85
        return (255 - pos * 3, 0, pos * 3)
    else:
        pos -= 170
        return (0, pos * 3, 255 - pos * 3)

def fade_effect(wait=0.01):
    for brightness_val in range(0, 101, 2):
        if not is_on or current_pattern != "fade":
            return
        temp_brightness = brightness_val / 100.0
        color = apply_brightness(current_color, temp_brightness)
        set_all(color)
        time.sleep(wait)
    for brightness_val in range(100, -1, -2):
        if not is_on or current_pattern != "fade":
            return
        temp_brightness = brightness_val / 100.0
        color = apply_brightness(current_color, temp_brightness)
        set_all(color)
        time.sleep(wait)

def chase_effect(wait=0.05):
    for q in range(3):
        for i in range(0, NUM_LEDS, 3):
            if not is_on or current_pattern != "chase":
                return
            clear()
            for j in range(NUM_LEDS):
                if (j + q) % 3 == 0:
                    np[j] = apply_brightness(current_color)
            np.write()
            time.sleep(wait)

def sound_reactive_effect():
    """LED effect that reacts to sound using MAX9814"""
    debug_counter = 0
    
    # Define colors
    base_color = (128, 0, 128)  # Red for normal/quiet
    loud_color = (255, 255, 0)  # Blue for loud/bass
    
    while is_on and sound_reactive:
        # Read sound level using MAX9814 method
        level = read_sound_level_max9814()
        
        # Change color based on threshold - SOLID colors, no brightness variation
        if level > SOUND_COLOR_CHANGE_THRESHOLD:
            # BLUE when loud - full brightness
            color = apply_brightness(loud_color, 1.0)
        else:
            # RED when quiet - full brightness
            color = apply_brightness(base_color, 1.0)
        
        set_all(color)
        
        # Debug output occasionally
        debug_counter += 1
        if debug_counter % 100 == 0:
            color_name = "Yellow" if level > SOUND_COLOR_CHANGE_THRESHOLD else "Purple"
            print(f"Sound: {level:.3f} | Color: {color_name}")
        
        time.sleep(0.005)
    
    if not sound_reactive:
        clear()

# Main LED control loop
def led_loop():
    global is_on, current_pattern, sound_reactive
    
    while True:
        if not is_on:
            clear()
            time.sleep(0.1)
            continue
        
        if sound_reactive:
            sound_reactive_effect()
        elif current_pattern == "solid":
            set_all(apply_brightness(current_color))
            time.sleep(0.1)
        elif current_pattern == "rainbow":
            rainbow_cycle()
        elif current_pattern == "fade":
            fade_effect()
        elif current_pattern == "chase":
            chase_effect()
        else:
            time.sleep(0.1)

# Main program
print("=" * 60)
print("Pico 2W LED Controller - MAX9814 Auto-Gain Sensor")
print("=" * 60)

# Calculate initial baseline
print("\nCalculating sound baseline...")
update_baseline()

print("\nInitializing Bluetooth...")
ble_controller = BLELEDController(BLE_NAME)

print("Starting LED control thread...")
_thread.start_new_thread(led_loop, ())

print(f"\nReady! Connect to '{BLE_NAME}' from your phone")
print("\nCommand Format:")
print("Power: [0, 0/1]")
print("Color: [1, R, G, B]")
print("Brightness: [2, 0-100]")
print("Pattern: [3, 0-3] (0=solid, 1=rainbow, 2=fade, 3=chase)")
print("Sound Reactive: [4, 0/1]")
print("\nMAX9814 sensor detected - using auto-gain algorithm")
print("=" * 60)

# UNCOMMENT TO AUTO-TEST
# print("\nAuto-enabling sound reactive mode in 3 seconds...")
# time.sleep(3)
# sound_reactive = True
# print("🔊 Sound reactive mode ENABLED!")

while True:
    time.sleep(1)