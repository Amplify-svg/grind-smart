import cv2
import numpy as np
import mss
import pydirectinput
import time
import os
import sys
import threading
import keyboard
import tkinter as tk
import winsound


# 1. Unpack image for the .exe
def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


class BobMacroApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Bob Farmer")
        # Increased height slightly to fit the new checkbox!
        self.root.geometry("250x180")
        self.root.attributes("-topmost", True)

        self.is_running = False
        self.macro_thread = None
        self.log_history = []  # Stores the last 5 logs for the overlay

        # --- IMAGE LOADING ---
        self.portalbutton = cv2.imread(resource_path('portalbutton.png'), 0)
        self.backpackbutton = cv2.imread(resource_path('backpackbutton.png'), 0)
        self.searchbar = cv2.imread(resource_path('searchbar.png'), 0)
        self.equipbutton = cv2.imread(resource_path('equipbutton.png'), 0)
        self.closebutton = cv2.imread(resource_path('closebutton.png'), 0)
        self.disconnectbutton = cv2.imread(resource_path('disconnectbutton.png'), 0)

        if self.portalbutton is None:
            print("ERROR: portalbutton.png not found!")
            sys.exit()
        if self.backpackbutton is None:
            print("ERROR: backpackbutton.png not found!")
            sys.exit()
        if self.searchbar is None:
            print("ERROR: searchbar.png not found!")
            sys.exit()
        if self.equipbutton is None:
            print("ERROR: equipbutton.png not found!")
            sys.exit()
        if self.closebutton is None:
            print("ERROR: closebutton.png not found!")
            sys.exit()
        if self.disconnectbutton is None:
            print("ERROR: disconnectbutton.png not found!")
            sys.exit()

        self.sct = mss.MSS()

        # --- MAIN UI SETUP ---
        self.status_label = tk.Label(root, text="Status: IDLE", font=("Helvetica", 12, "bold"), fg="red")
        self.status_label.pack(pady=5)

        # ADDED: The Checkbox variable and UI element
        self.do_equip_replica = tk.BooleanVar(value=True)  # Defaults to checked
        self.equip_checkbox = tk.Checkbutton(root, text="Equip Replica on Start", variable=self.do_equip_replica)
        self.equip_checkbox.pack(pady=2)

        self.start_btn = tk.Button(root, text="Start (F1)", command=self.start_macro, width=20, bg="#90EE90")
        self.start_btn.pack(pady=2)

        self.stop_btn = tk.Button(root, text="Stop (F2)", command=self.stop_macro, width=20, bg="#FFB6C1",
                                  state=tk.DISABLED)
        self.stop_btn.pack(pady=2)

        # --- GHOST OVERLAY SETUP ---
        self.osd = tk.Toplevel(self.root)
        self.osd.overrideredirect(True)  # Removes the title bar and borders
        self.osd.attributes("-topmost", True)

        # The magic: Turns the black background completely invisible and click-through
        self.osd.attributes("-transparentcolor", "black")
        self.osd.config(bg="black")

        # Position it in the bottom left corner
        screen_h = self.root.winfo_screenheight()
        self.osd.geometry(f"500x150+10+{screen_h - 200}")

        # The text label (Lime green text on the invisible black background)
        self.osd_label = tk.Label(self.osd, text="Macro Ready...", font=("Consolas", 14, "bold"),
                                  fg="lime", bg="black", justify="left")
        self.osd_label.pack(anchor="sw", side="bottom")

        # Global Hotkeys
        keyboard.add_hotkey('f1', self.start_macro)
        keyboard.add_hotkey('f2', self.stop_macro)

    def log(self, message):
        """Prints to the console AND updates the ghost overlay."""
        print(message)
        self.log_history.append(message)
        if len(self.log_history) > 5:
            self.log_history.pop(0)  # Keep only the last 5 lines

        formatted_text = "\n".join(self.log_history)
        # Use .after to safely update the tkinter GUI from the background thread
        self.root.after(0, self.update_osd, formatted_text)

    def update_osd(self, text):
        self.osd_label.config(text=text)

    def start_macro(self):
        if not self.is_running:
            self.is_running = True
            self.status_label.config(text="Status: RUNNING", fg="green")
            self.start_btn.config(state=tk.DISABLED)
            self.stop_btn.config(state=tk.NORMAL)
            self.equip_checkbox.config(state=tk.DISABLED)  # Lock checkbox while running

            # Spin up the background thread
            self.macro_thread = threading.Thread(target=self.macro_loop)
            self.macro_thread.daemon = True
            self.macro_thread.start()

            self.watchdog_thread = threading.Thread(target=self.watchdog_loop)
            self.watchdog_thread.daemon = True
            self.watchdog_thread.start()

    def stop_macro(self):
        if self.is_running:
            self.is_running = False
            self.status_label.config(text="Status: IDLE", fg="red")
            self.start_btn.config(state=tk.NORMAL)
            self.stop_btn.config(state=tk.DISABLED)
            self.equip_checkbox.config(state=tk.NORMAL)  # Unlock checkbox
            print("\n--- Macro Stopped by User ---")

    def safe_sleep(self, duration):
        """Sleeps in tiny chunks. If F2 is pressed, it instantly breaks the sleep."""
        end_time = time.time() + duration
        while time.time() < end_time and self.is_running:
            time.sleep(0.1)

    def find_image(self, template_img, threshold=0.8):
        """
        Scans all monitors for the given image.
        Returns (x, y) coordinates if found, otherwise returns None.
        """
        w, h = template_img.shape[::-1]

        for monitor in self.sct.monitors[1:]:
            if not self.is_running:
                return None

            screenshot = np.array(self.sct.grab(monitor))
            screen_gray = cv2.cvtColor(screenshot, cv2.COLOR_BGRA2GRAY)

            result = cv2.matchTemplate(screen_gray, template_img, cv2.TM_CCOEFF_NORMED)
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

            if max_val >= threshold:
                center_x = max_loc[0] + monitor["left"] + int(w / 2)
                center_y = max_loc[1] + monitor["top"] + int(h / 2)
                return (center_x, center_y)

        return None

    def watchdog_loop(self):
        """A dedicated background thread that ONLY looks for the disconnect screen."""
        watchdog_sct = mss.MSS()

        while self.is_running:
            # Only check every 2 seconds to keep your CPU usage low
            time.sleep(2)

            if not self.is_running:
                break

            if hasattr(self, 'disconnectbutton') and self.disconnectbutton is not None:
                for monitor in watchdog_sct.monitors[1:]:

                    # Calculate a box that is exactly 50% of the screen size
                    box_width = int(monitor["width"] * 0.5)
                    box_height = int(monitor["height"] * 0.5)

                    # Calculate the top-left corner so the box sits perfectly in the center
                    center_box = {
                        "top": monitor["top"] + int((monitor["height"] - box_height) / 2),
                        "left": monitor["left"] + int((monitor["width"] - box_width) / 2),
                        "width": box_width,
                        "height": box_height
                    }

                    # Tell mss to ONLY screenshot that center box
                    screenshot = np.array(watchdog_sct.grab(center_box))
                    screen_gray = cv2.cvtColor(screenshot, cv2.COLOR_BGRA2GRAY)

                    result = cv2.matchTemplate(screen_gray, self.disconnectbutton, cv2.TM_CCOEFF_NORMED)
                    _, max_val, _, _ = cv2.minMaxLoc(result)

                    # Using your perfectly tuned 0.9 threshold!
                    if max_val >= 0.9:
                        self.log("Disconnected: REJOIN diddy blud")

                        # 1. Instantly kill the main macro loops
                        self.is_running = False

                        # 2. Tell the tkinter GUI to update the buttons safely
                        self.root.after(0, self.stop_macro)

                        # 3. Blare the alarm continuously, but STOP if F2 is pressed!
                        for _ in range(25):
                            if not self.is_running:  # INSTANT KILL SWITCH
                                break
                            winsound.Beep(1000, 500)
                            time.sleep(0.1)

                        return  # Shut down the watchdog thread

    def macro_loop(self):
        self.log("Starting Bob farm in 3 seconds. Focus Roblox.")
        self.safe_sleep(3)

        # ADDED: Check if the user wants to equip the replica
        if self.do_equip_replica.get():
            counter = 0
            while self.is_running:
                # --- Open Inventory ---
                backpack_button = self.find_image(self.backpackbutton, threshold=0.8)

                if backpack_button and self.is_running:
                    self.log("Found Inventory. Finding search bar...")
                    center_x, center_y = backpack_button
                    pydirectinput.moveTo(center_x - 1, center_y - 1)
                    pydirectinput.click(center_x, center_y)
                    time.sleep(0.2)
                    break
                elif self.is_running:
                    self.log("Couldn't find inventory. Waiting...")
                    counter += 1
                    time.sleep(1)
                    if counter == 1:
                        self.log("Couldn't find inventory. Resetting...")
                        pydirectinput.keyDown('esc')
                        time.sleep(.2)
                        pydirectinput.keyUp('esc')
                        time.sleep(.2)
                        pydirectinput.keyDown('r')
                        time.sleep(.2)
                        pydirectinput.keyUp('r')
                        time.sleep(.2)
                        pydirectinput.keyDown('enter')
                        time.sleep(.2)
                        pydirectinput.keyUp('enter')

            counter = 0
            while self.is_running:
                # --- Search Replica ---
                search_bar = self.find_image(self.searchbar, threshold=0.8)

                if search_bar and self.is_running:
                    self.log("Found search bar. Searching for replica...")
                    center_x, center_y = search_bar
                    pydirectinput.moveTo(center_x - 1, center_y - 1)
                    pydirectinput.click(center_x, center_y)
                    time.sleep(0.2)
                    pydirectinput.write('replica')
                    pydirectinput.press('enter')
                    time.sleep(.2)
                    break
                elif self.is_running:
                    self.log("Couldn't find search bar. Waiting...")
                    counter += 1
                    time.sleep(1)
                    if counter == 5:
                        self.log("Guessing searchPos...")
                        pydirectinput.moveTo(962 - 1, 382 - 1)
                        time.sleep(.1)
                        pydirectinput.click(962, 382)
                        time.sleep(.2)
                        pydirectinput.write('replica')
                        pydirectinput.press('enter')
                        counter = 0
                        time.sleep(.2)
                        break

            counter = 0
            while self.is_running:
                # --- Equip Replica ---
                equip_button = self.find_image(self.equipbutton, threshold=0.8)

                if equip_button and self.is_running:
                    self.log("Found Equip button. Equipping Replica...")
                    center_x, center_y = equip_button
                    pydirectinput.moveTo(center_x - 1, center_y - 1)
                    pydirectinput.click(center_x, center_y)
                    time.sleep(0.2)
                    break
                elif self.is_running:
                    self.log("Couldn't find Equip button. Restarting.")
                    self.stop_macro()
                    break

            while self.is_running:
                # --- Close Inventory ---
                close_button = self.find_image(self.closebutton, threshold=0.8)

                if close_button and self.is_running:
                    self.log("Found Close button. Closing Inventory...")
                    center_x, center_y = close_button
                    pydirectinput.moveTo(center_x - 1, center_y - 1)
                    pydirectinput.click(center_x, center_y)
                    time.sleep(0.2)
                    break
                elif self.is_running:
                    self.log("Couldn't find close button. Restarting.")
                    self.stop_macro()
                    break
        else:
            self.log("Skipping Replica Equip...")

        # If they stopped the macro during the inventory sequence, exit safely
        if not self.is_running: return

        # Reset character (runs whether they equipped the replica or skipped it)
        self.log("Resetting character...")
        pydirectinput.keyDown('esc')
        time.sleep(.2)
        pydirectinput.keyUp('esc')
        time.sleep(.2)
        pydirectinput.keyDown('r')
        time.sleep(.2)
        pydirectinput.keyUp('r')
        time.sleep(.2)
        pydirectinput.keyDown('enter')
        time.sleep(.2)
        pydirectinput.keyUp('enter')

        self.safe_sleep(3.2)

        while self.is_running:
            # --- LOBBY STATE ---
            portal_button = self.find_image(self.portalbutton, threshold=0.8)

            if portal_button and self.is_running:
                self.log("Spawned in lobby. Aligning to portal...")
                center_x, center_y = portal_button

                pydirectinput.moveTo(center_x - 1, center_y - 1)
                pydirectinput.click(center_x, center_y)
                time.sleep(0.2)

                self.log("Walking into portal...")
                pydirectinput.keyDown('a')
                pydirectinput.keyDown('s')
                self.safe_sleep(0.5)
                pydirectinput.keyUp('a')
                pydirectinput.keyUp('s')

                # --- ARENA STATE ---
                self.log("Entered Arena. Using Replica...")
                pydirectinput.keyDown('e')
                time.sleep(.1)
                pydirectinput.keyUp('e')

                self.log("Resetting...")
                pydirectinput.keyDown('esc')
                time.sleep(.1)
                pydirectinput.keyUp('esc')
                time.sleep(.1)
                pydirectinput.keyDown('r')
                time.sleep(.1)
                pydirectinput.keyUp('r')
                time.sleep(.1)
                pydirectinput.keyDown('enter')
                time.sleep(.1)
                pydirectinput.keyUp('enter')

                self.safe_sleep(3.5)

            elif self.is_running:
                self.log('Searching for portal...')
                counter += 1
                self.safe_sleep(1)

                if counter == 5 and self.is_running:
                    pydirectinput.keyDown('esc')
                    time.sleep(.1)
                    pydirectinput.keyUp('esc')
                    time.sleep(.1)
                    pydirectinput.keyDown('r')
                    time.sleep(.1)
                    pydirectinput.keyUp('r')
                    time.sleep(.1)
                    pydirectinput.keyDown('enter')
                    time.sleep(.1)
                    pydirectinput.keyUp('enter')
                    self.safe_sleep(5)
                    counter = 0


# Start the application
if __name__ == "__main__":
    root = tk.Tk()
    app = BobMacroApp(root)
    root.mainloop()