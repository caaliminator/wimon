#pragma once
/* ---- edit these per node, then:  idf.py set-target esp32c5 && idf.py build flash monitor ---- */
#define WIMON_NODE_ID          "N1"                          /* Atheneum zones: N1 reading hall, N2 graduates wing, N3 west wing */
#define WIMON_WIFI_SSID        "EXAMPLE-SSID"                  /* placeholder - confirm with the network office */
#define WIMON_WIFI_PASS        "change-me"
#define WIMON_SERVER_URL       "http://192.168.1.20:5000"    /* the laptop running WiMon-CSUCC (run.bat lan) */
#define WIMON_API_KEY          ""                            /* from Nodes -> Key, only if "Require API key" is on */
#define WIMON_GW_FILE_URL      "http://192.168.1.20:5000/testfile.bin"   /* served by the WiMon server itself */
#define WIMON_INET_FILE_URL    "http://example.com/small-test-file.bin"  /* small external file (few MB), approved by CSUCC IT */
#define WIMON_PING_GW_IP       "192.168.1.20"            /* the WiMon server (same machine as above) */
#define WIMON_PING_INET_IP     "1.1.1.1"
#define WIMON_INTERVAL_S       300                            /* one test cycle every 5 minutes */
#define WIMON_BATCH_MAX        12                             /* buffered records kept while the server is unreachable */
#define WIMON_DL_MAX_BYTES     (2 * 1024 * 1024)              /* cap per throughput test */
