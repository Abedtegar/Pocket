window.DEMO_DATA = {
 "severity": {
  "panic": 3,
  "weapon": 2,
  "hr_high": 2,
  "hr_low": 2,
  "glasses_offline": 2,
  "battery_critical": 2,
  "zone_enter": 1,
  "gps_lost": 1,
  "battery_low": 1,
  "custom": 1
 },
 "settings": {
  "heart_rate": {
   "high_bpm": 120,
   "low_bpm": 45,
   "sustain_s": 10,
   "require_finger": true
  },
  "vision": {
   "conf": 0.45,
   "iou": 0.45,
   "temporal_n": 3,
   "temporal_m": 5,
   "max_fps": 3,
   "classes": [
    "gunting",
    "pisau"
   ]
  },
  "alerts": {
   "cooldown_s": {
    "weapon": 60,
    "hr_high": 120,
    "hr_low": 120,
    "zone_enter": 300,
    "panic": 10,
    "glasses_offline": 300,
    "gps_lost": 300,
    "battery_low": 600,
    "battery_critical": 300,
    "custom": 10
   }
  },
  "power": {
   "low_pct": 20,
   "critical_pct": 8,
   "shutdown_pct": 5,
   "capacity_mah": 0,
   "fake_voltage": null
  },
  "glasses": {
   "offline_timeout_s": 15
  },
  "gps": {
   "stale_s": 30
  },
  "speaker": {
   "volume_pct": 100
  }
 },
 "sensor": {
  "framesize": "QVGA",
  "quality": 12,
  "brightness": 0,
  "contrast": 0,
  "saturation": 0,
  "sharpness": 0,
  "awb": 1,
  "wb_mode": 0,
  "aec": 1,
  "aec_value": 300,
  "ae_level": 0,
  "agc": 1,
  "agc_gain": 0,
  "gainceiling": 2,
  "hmirror": 0,
  "vflip": 0,
  "lenc": 1,
  "bpc": 0,
  "wpc": 1,
  "raw_gma": 1,
  "dcw": 1
 },
 "preprocess": {
  "enabled": true,
  "rotate": 0,
  "flip": "none",
  "brightness": 0,
  "contrast": 1.0,
  "saturation": 1.0,
  "gamma": 1.0,
  "clahe": false,
  "clahe_clip": 2.0,
  "sharpen": 0.0,
  "denoise": false,
  "roi": null
 },
 "workspace": {
  "blocks": {
   "languageVersion": 0,
   "blocks": [
    {
     "type": "guardian_when_event",
     "id": "d_panic",
     "x": 20,
     "y": 20,
     "fields": {
      "EVENT": "panic"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_panic_snd",
        "fields": {
         "SOUND": "panic.wav",
         "PRIORITY": "3"
        },
        "next": {
         "block": {
          "type": "guardian_set_alarm",
          "id": "d_panic_alarm",
          "next": {
           "block": {
            "type": "guardian_notify_event",
            "id": "d_panic_tg"
           }
          }
         }
        }
       }
      }
     }
    },
    {
     "type": "guardian_when_event",
     "id": "d_weapon",
     "x": 20,
     "y": 170,
     "fields": {
      "EVENT": "weapon"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_weapon_snd",
        "fields": {
         "SOUND": "weapon.wav",
         "PRIORITY": "2"
        },
        "next": {
         "block": {
          "type": "guardian_set_alarm",
          "id": "d_weapon_alarm",
          "next": {
           "block": {
            "type": "guardian_notify_event",
            "id": "d_weapon_tg"
           }
          }
         }
        }
       }
      }
     }
    },
    {
     "type": "guardian_when_event",
     "id": "d_hr_high",
     "x": 20,
     "y": 320,
     "fields": {
      "EVENT": "hr_high"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_hr_high_snd",
        "fields": {
         "SOUND": "hr.wav",
         "PRIORITY": "2"
        },
        "next": {
         "block": {
          "type": "guardian_set_alarm",
          "id": "d_hr_high_alarm",
          "next": {
           "block": {
            "type": "guardian_notify_event",
            "id": "d_hr_high_tg"
           }
          }
         }
        }
       }
      }
     }
    },
    {
     "type": "guardian_when_event",
     "id": "d_hr_low",
     "x": 20,
     "y": 470,
     "fields": {
      "EVENT": "hr_low"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_hr_low_snd",
        "fields": {
         "SOUND": "hr.wav",
         "PRIORITY": "2"
        },
        "next": {
         "block": {
          "type": "guardian_set_alarm",
          "id": "d_hr_low_alarm",
          "next": {
           "block": {
            "type": "guardian_notify_event",
            "id": "d_hr_low_tg"
           }
          }
         }
        }
       }
      }
     }
    },
    {
     "type": "guardian_when_event",
     "id": "d_zone_enter",
     "x": 20,
     "y": 620,
     "fields": {
      "EVENT": "zone_enter"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_zone_enter_snd",
        "fields": {
         "SOUND": "zone.wav",
         "PRIORITY": "1"
        },
        "next": {
         "block": {
          "type": "guardian_notify_event",
          "id": "d_zone_enter_tg"
         }
        }
       }
      }
     }
    },
    {
     "type": "guardian_when_event",
     "id": "d_glasses_offline",
     "x": 20,
     "y": 770,
     "fields": {
      "EVENT": "glasses_offline"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_glasses_offline_snd",
        "fields": {
         "SOUND": "offline.wav",
         "PRIORITY": "2"
        },
        "next": {
         "block": {
          "type": "guardian_notify_event",
          "id": "d_glasses_offline_tg"
         }
        }
       }
      }
     }
    },
    {
     "type": "guardian_when_event",
     "id": "d_battery_low",
     "x": 20,
     "y": 920,
     "fields": {
      "EVENT": "battery_low"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_battery_low_snd",
        "fields": {
         "SOUND": "battery.wav",
         "PRIORITY": "1"
        },
        "next": {
         "block": {
          "type": "guardian_notify_event",
          "id": "d_battery_low_tg"
         }
        }
       }
      }
     }
    },
    {
     "type": "guardian_when_event",
     "id": "d_battery_critical",
     "x": 20,
     "y": 1070,
     "fields": {
      "EVENT": "battery_critical"
     },
     "inputs": {
      "DO": {
       "block": {
        "type": "guardian_play_sound",
        "id": "d_battery_critical_snd",
        "fields": {
         "SOUND": "battery.wav",
         "PRIORITY": "2"
        },
        "next": {
         "block": {
          "type": "guardian_notify_event",
          "id": "d_battery_critical_tg"
         }
        }
       }
      }
     }
    }
   ]
  }
 },
 "catalog": {
  "events": {
   "panic": "Tombol panic ditekan",
   "weapon": "Senjata tajam terdeteksi",
   "hr_high": "Detak jantung tinggi",
   "hr_low": "Detak jantung rendah",
   "zone_enter": "Masuk zona rawan",
   "glasses_offline": "Kacamata terputus",
   "gps_lost": "GPS hilang",
   "battery_low": "Baterai rendah",
   "battery_critical": "Baterai kritis"
  },
  "sensor_numbers": {
   "bpm": "detak jantung (bpm)",
   "battery_pct": "baterai pocket (%)",
   "battery_v": "baterai pocket (V)",
   "glasses_batt_v": "baterai kacamata (V)",
   "rssi": "sinyal Wi-Fi kacamata (dBm)",
   "gps_sats": "jumlah satelit GPS",
   "detect_conf": "akurasi deteksi senjata saat ini (%)",
   "hour": "jam sekarang (0-23)",
   "minute": "menit sekarang"
  },
  "sensor_bools": {
   "finger": "sensor detak menempel",
   "glasses_online": "kacamata online",
   "gps_fix": "GPS dapat lokasi",
   "internet": "internet tersedia",
   "alarm_active": "alarm sedang aktif",
   "object_detected": "senjata terlihat di kamera"
  },
  "event_numbers": {
   "conf_pct": "akurasi deteksi (%)",
   "bpm": "detak jantung (bpm)",
   "battery_pct": "baterai (%)"
  },
  "event_texts": {
   "label": "nama objek",
   "zone": "nama zona",
   "type": "jenis event"
  },
  "priorities": {
   "1": "rendah",
   "2": "tinggi",
   "3": "darurat"
  },
  "led_colors": [
   "red",
   "green",
   "blue",
   "yellow",
   "purple",
   "cyan",
   "white"
  ],
  "led_patterns": [
   "solid",
   "fast",
   "slow",
   "blink2",
   "heartbeat"
  ],
  "template_keys": [
   "waktu",
   "jam",
   "event",
   "judul",
   "objek",
   "akurasi",
   "zona",
   "bpm",
   "baterai",
   "lokasi",
   "maps"
  ],
  "sounds": [],
  "zones": []
 },
 "sounds": [
  {
   "id": "battery.wav",
   "label": "battery",
   "builtin": true,
   "size": 17682,
   "duration_s": 0.4
  },
  {
   "id": "hr.wav",
   "label": "hr",
   "builtin": true,
   "size": 35320,
   "duration_s": 0.8
  },
  {
   "id": "offline.wav",
   "label": "offline",
   "builtin": true,
   "size": 39732,
   "duration_s": 0.9
  },
  {
   "id": "panic.wav",
   "label": "panic",
   "builtin": true,
   "size": 141164,
   "duration_s": 3.2
  },
  {
   "id": "ready.wav",
   "label": "ready",
   "builtin": true,
   "size": 74132,
   "duration_s": 1.68
  },
  {
   "id": "test.wav",
   "label": "test",
   "builtin": true,
   "size": 13274,
   "duration_s": 0.3
  },
  {
   "id": "weapon.wav",
   "label": "weapon",
   "builtin": true,
   "size": 57374,
   "duration_s": 1.3
  },
  {
   "id": "zone.wav",
   "label": "zone",
   "builtin": true,
   "size": 30912,
   "duration_s": 0.7
  }
 ]
};
