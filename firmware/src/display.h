// ESP32-3248S035 (3.5" CYD): ST7796 panel, GT911 (C) or XPT2046 (R) touch.
#pragma once
#define LGFX_USE_V1
#include <LovyanGFX.hpp>

class CydDisplay : public lgfx::LGFX_Device {
  lgfx::Panel_ST7796 _panel;
  lgfx::Bus_SPI _bus;
  lgfx::Light_PWM _light;
  lgfx::Touch_GT911 _gt911;
  lgfx::Touch_XPT2046 _xpt;

 public:
  CydDisplay() {
    {
      auto c = _bus.config();
      c.spi_host = HSPI_HOST;
      c.freq_write = 40000000;
      c.freq_read = 8000000;
      c.pin_sclk = 14;
      c.pin_mosi = 13;
      c.pin_miso = 12;
      c.pin_dc = 2;
      c.dma_channel = SPI_DMA_CH_AUTO;
      _bus.config(c);
      _panel.setBus(&_bus);
    }
    {
      auto c = _panel.config();
      c.pin_cs = 15;
      c.pin_rst = -1;
      c.panel_width = 320;
      c.panel_height = 480;
      c.readable = false;  // SDO is not connected on this board
      c.invert = false;
      c.rgb_order = false;
      c.bus_shared = true;
      _panel.config(c);
    }
    {
      auto c = _light.config();
      c.pin_bl = 27;
      c.freq = 12000;
      c.pwm_channel = 7;
      _light.config(c);
      _panel.setLight(&_light);
    }
    setPanel(&_panel);
  }

  // Call before init(). The two board variants differ only in touch chip.
  void useTouch(bool capacitive) {
    if (capacitive) {
      auto c = _gt911.config();
      c.i2c_port = 0;
      c.pin_sda = 33;
      c.pin_scl = 32;
      c.pin_rst = 25;
      c.pin_int = -1;
      c.freq = 400000;
      c.x_max = 319;
      c.y_max = 479;
      _gt911.config(c);
      _panel.setTouch(&_gt911);
    } else {
      auto c = _xpt.config();
      c.spi_host = HSPI_HOST;
      c.pin_sclk = 14;
      c.pin_mosi = 13;
      c.pin_miso = 12;
      c.pin_cs = 33;
      c.pin_int = 36;
      c.freq = 1000000;
      c.bus_shared = true;
      c.x_min = 300;
      c.x_max = 3900;
      c.y_min = 300;
      c.y_max = 3900;
      _xpt.config(c);
      _panel.setTouch(&_xpt);
    }
  }
};
