# *****************************************************************************
# * | File        :	  epd7in3f.py
# * | Author      :   Waveshare team
# * | Function    :   Electronic paper driver
# * | Info        :
# *----------------
# * | This version:   V1.0
# * | Date        :   2022-10-20
# # | Info        :   python demo
# -----------------------------------------------------------------------------
# ******************************************************************************/
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documnetation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to  whom the Software is
# furished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS OR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
#
# Modified for divineMedium: the frame rate is settable, the busy-wait can time
# out, the fixed delays are cut, the buffer is packed by numpy, and a repaint can
# be cut short (display_cut).
#

import logging
import time
from . import epdconfig

import numpy as np
from PIL import Image

# Display resolution
EPD_WIDTH       = 400
EPD_HEIGHT      = 600

# PLL (0x30), the frame clock. The waveform is a fixed count of frames, so a faster
# clock shortens the whole repaint evenly: every pulse by the same share, and the
# charge each colour is given still balances. Time to repaint, measured at room
# temperature (the panel's datasheet: 12 s, typical, at 25C):
#   0x08 (Waveshare's) 19.0 s   0x04 14.7 s   0x05 12.7 s   0x06 11.2 s   0x07 9.5 s
FRAME_RATE_STOCK = 0x08
FRAME_RATES = (0x03, 0x04, 0x05, 0x06, 0x07, FRAME_RATE_STOCK)

BUSY_FALL_MS = 10       # for BUSY to fall after a command, before it is read
BUSY_BEGIN_TIMEOUT = 2  # seconds, for a refresh to begin
BUSY_TIMEOUT = 120      # seconds; a stock repaint in the cold may take about 50

logger = logging.getLogger(__name__)

class EPD:
    def __init__(self, frame_rate=FRAME_RATE_STOCK):
        if frame_rate not in FRAME_RATES:
            raise ValueError("frame rate %r is not one of %s" % (frame_rate, FRAME_RATES))
        self.frame_rate = frame_rate
        self.reset_pin = epdconfig.RST_PIN
        self.dc_pin = epdconfig.DC_PIN
        self.busy_pin = epdconfig.BUSY_PIN
        self.cs_pin = epdconfig.CS_PIN
        self.width = EPD_WIDTH
        self.height = EPD_HEIGHT
        self.BLACK  = 0x000000   #   0000  BGR
        self.WHITE  = 0xffffff   #   0001
        self.YELLOW = 0x00ffff   #   0010
        self.RED    = 0x0000ff   #   0011
        self.BLUE   = 0xff0000   #   0101
        self.GREEN  = 0x00ff00   #   0110
        

    # Hardware reset
    def reset(self):
        epdconfig.digital_write(self.reset_pin, 1)
        epdconfig.delay_ms(20) 
        epdconfig.digital_write(self.reset_pin, 0)         # module reset
        epdconfig.delay_ms(2)
        epdconfig.digital_write(self.reset_pin, 1)
        epdconfig.delay_ms(20)   

    def send_command(self, command):
        epdconfig.digital_write(self.dc_pin, 0)
        epdconfig.digital_write(self.cs_pin, 0)
        epdconfig.spi_writebyte([command])
        epdconfig.digital_write(self.cs_pin, 1)

    def send_data(self, data):
        epdconfig.digital_write(self.dc_pin, 1)
        epdconfig.digital_write(self.cs_pin, 0)
        epdconfig.spi_writebyte([data])
        epdconfig.digital_write(self.cs_pin, 1)
        
    # send a lot of data   
    def send_data2(self, data):
        epdconfig.digital_write(self.dc_pin, 1)
        epdconfig.digital_write(self.cs_pin, 0)
        epdconfig.spi_writebyte2(data)
        epdconfig.digital_write(self.cs_pin, 1)
        
    def ReadBusyH(self):
        logger.debug("e-Paper busy H")
        epdconfig.delay_ms(BUSY_FALL_MS)
        deadline = time.monotonic() + BUSY_TIMEOUT
        while(epdconfig.digital_read(self.busy_pin) == 0):      # 0: busy, 1: idle
            if time.monotonic() > deadline:
                raise TimeoutError("e-Paper still busy after %d s" % BUSY_TIMEOUT)
            epdconfig.delay_ms(5)
        logger.debug("e-Paper busy H release")

    def StartRefresh(self):
        self.send_command(0x04) # POWER_ON
        self.ReadBusyH()

        self.send_command(0x06)
        self.send_data(0x6F)
        self.send_data(0x1F)
        self.send_data(0x17)
        self.send_data(0x27)

        self.send_command(0x12) # DISPLAY_REFRESH
        self.send_data(0X00)

    def TurnOnDisplay(self):
        self.StartRefresh()
        self.ReadBusyH()
        self.PowerOff()

    def PowerOff(self):
        self.send_command(0x02) # POWER_OFF
        self.send_data(0X00)
        self.ReadBusyH()
        
    def init(self):
        if (epdconfig.module_init() != 0):
            return -1
        # EPD hardware init start
        self.reset()
        self.ReadBusyH()
        epdconfig.delay_ms(30)

        self.send_command(0xAA)   
        self.send_data(0x49)
        self.send_data(0x55)
        self.send_data(0x20)
        self.send_data(0x08)
        self.send_data(0x09)
        self.send_data(0x18)

        self.send_command(0x01)
        self.send_data(0x3F)

        self.send_command(0x00)  
        self.send_data(0x5F)
        self.send_data(0x69)

        self.send_command(0x05)
        self.send_data(0x40)
        self.send_data(0x1F)
        self.send_data(0x1F)
        self.send_data(0x2C)

        self.send_command(0x08)
        self.send_data(0x6F)
        self.send_data(0x1F)
        self.send_data(0x1F)
        self.send_data(0x22)

        self.send_command(0x06)
        self.send_data(0x6F)
        self.send_data(0x1F)
        self.send_data(0x17)
        self.send_data(0x17)

        self.send_command(0x03)
        self.send_data(0x00)
        self.send_data(0x54)
        self.send_data(0x00)
        self.send_data(0x44) 

        self.send_command(0x60)
        self.send_data(0x02)
        self.send_data(0x00)

        self.send_command(0x30)
        self.send_data(self.frame_rate)

        self.send_command(0x50)
        self.send_data(0x3F)

        self.send_command(0x61)
        self.send_data(0x01)
        self.send_data(0x90)
        self.send_data(0x02) 
        self.send_data(0x58)

        self.send_command(0xE3)
        self.send_data(0x2F)

        self.send_command(0x84)
        self.send_data(0x01)
        self.ReadBusyH()
        return 0

    def getbuffer(self, image):
        # Create a pallette with the 7 colors supported by the panel
        pal_image = Image.new("P", (1,1))
        pal_image.putpalette( (0,0,0,  255,255,255,  255,255,0,  255,0,0,  0,0,0,  0,0,255,  0,255,0) + (0,0,0)*249)

        # Check if we need to rotate the image
        imwidth, imheight = image.size
        if(imwidth == self.width and imheight == self.height):
            image_temp = image
        elif(imwidth == self.height and imheight == self.width):
            image_temp = image.rotate(90, expand=True)
        else:
            logger.warning("Invalid image dimensions: %d x %d, expected %d x %d" % (imwidth, imheight, self.width, self.height))

        # Convert the soruce image to the 7 colors, dithering if needed
        image_6color = image_temp.convert("RGB").quantize(palette=pal_image)
        pixels = np.frombuffer(image_6color.tobytes('raw'), dtype=np.uint8)

        # PIL does not support 4 bit color, so pack the 4 bits of color
        # into a single byte to transfer to the panel
        return ((pixels[0::2] << 4) | pixels[1::2]).tobytes()

    def display(self, image):
        self.send_command(0x10)
        self.send_data2(image)

        self.TurnOnDisplay()

    def display_cut(self, image, cut_ms):
        # The waveform abandoned cut_ms after it begins, when the words already stand
        # in two inks. Counted from BUSY falling, for the time the controller takes to
        # begin varies. Each such repaint leaves a little charge on every pixel: let
        # few follow one another, and then a whole one.
        # After FreeInk's driver for the M5Stack PaperColor:
        # https://github.com/serialx/freeink-sdk
        self.send_command(0x10)
        self.send_data2(image)

        self.StartRefresh()
        deadline = time.monotonic() + BUSY_BEGIN_TIMEOUT
        while epdconfig.digital_read(self.busy_pin) == 1:
            if time.monotonic() > deadline:
                raise TimeoutError("e-Paper did not begin its refresh")
            epdconfig.delay_ms(0.2)
        epdconfig.delay_ms(cut_ms)
        self.reset()
        self.ReadBusyH()
        self.PowerOff()

    def Clear(self, color=0x11):
        self.send_command(0x10)
        self.send_data2([color] * int(self.height) * int(self.width/2))

        self.TurnOnDisplay()

    def sleep(self):
        self.send_command(0x07) # DEEP_SLEEP
        self.send_data(0XA5)
        
        epdconfig.delay_ms(2000)
        epdconfig.module_exit()
### END OF FILE ###

