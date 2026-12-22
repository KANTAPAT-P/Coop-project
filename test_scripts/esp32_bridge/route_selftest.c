// ทดสอบ route.c ของ bridge บนโน้ตบุ๊ก (ไม่ต้องมีบอร์ด)
//   clang -std=c11 -Wall -Wextra -fsanitize=address,undefined -o %TEMP%/route_selftest.exe route_selftest.c
//   (Windows ไม่มี ASan ใน clang บางชุด → ตัด -fsanitize ออกได้)
// ทดสอบสองทาง: บรรทัดที่ถูกต้องต้องแยกถูก · บรรทัดผิดรูปต้องถูกปฏิเสธ (ไม่ใช่ผ่านเงียบๆ)
#include <stdio.h>
#include <string.h>
#include "../../firmware/uart_mqtt_bridge/main/route.c"

static int fails, runs;

static void expect(const char *name, const char *line, route_result_t want_r,
                   const char *want_child, const char *want_own, long long want_ts)
{
    char child[256], own[256];
    size_t cl, ol;
    int64_t ts;
    runs++;
    route_result_t r = route_split(line, strlen(line), "m1w_", child, sizeof child, &cl, own, sizeof own, &ol, &ts);
    int ok = r == want_r;
    if (ok && r == ROUTE_OK) {
        ok = strcmp(child, want_child) == 0 && strcmp(own, want_own) == 0 && ts == want_ts
             && cl == strlen(want_child) && ol == strlen(want_own);
    }
    printf("%s  %s\n", ok ? "PASS" : "FAIL", name);
    if (!ok) {
        fails++;
        printf("      r=%s child=[%s] own=[%s] ts=%lld\n", route_result_str(r),
               r == ROUTE_OK ? child : "", r == ROUTE_OK ? own : "", (long long)ts);
    }
}

int main(void)
{
    // รูปจริงที่ relay.py ส่ง (ตัดให้สั้น)
    expect("wrapped + m1w status",
           "{\"ts\":1797906826471,\"values\":{\"seq\":785,\"rms_x\":0.0029,\"m1w_rx\":11,\"temp_c\":31.5,\"m1w_miss\":0}}",
           ROUTE_OK, "{\"seq\":785,\"rms_x\":0.0029,\"temp_c\":31.5}", "{\"m1w_rx\":11,\"m1w_miss\":0}", 1797906826471LL);
    expect("wrapped, child only",
           "{\"ts\":5,\"values\":{\"seq\":1}}", ROUTE_OK, "{\"seq\":1}", "", 5);
    expect("wrapped, own only",
           "{\"values\":{\"m1w_rx\":3},\"ts\":7}", ROUTE_OK, "", "{\"m1w_rx\":3}", 7);
    expect("flat, no ts",
           "{\"seq\":2,\"m1w_dup\":1}", ROUTE_OK, "{\"seq\":2}", "{\"m1w_dup\":1}", 0);
    expect("spaces + nested + string with , } and escaped quote",
           " { \"ts\" : 9 , \"values\" : { \"seq\" : 3 , \"note\" : \"a,}\\\"b\" , \"arr\" : [1,{\"x\":2}] , \"m1w_bad\" : 0 } } ",
           ROUTE_OK, "{\"seq\":3,\"note\":\"a,}\\\"b\",\"arr\":[1,{\"x\":2}]}", "{\"m1w_bad\":0}", 9);
    expect("key 'm1w' without underscore stays child",
           "{\"m1w\":1,\"m1w_x\":2}", ROUTE_OK, "{\"m1w\":1}", "{\"m1w_x\":2}", 0);

    // ต้องถูกปฏิเสธ
    expect("empty object", "{}", ROUTE_EMPTY, "", "", 0);
    expect("empty values", "{\"ts\":1,\"values\":{}}", ROUTE_EMPTY, "", "", 0);
    expect("values not object", "{\"ts\":1,\"values\":5}", ROUTE_SHAPE, "", "", 0);
    expect("ts not integer", "{\"ts\":1.5,\"values\":{\"seq\":1}}", ROUTE_SHAPE, "", "", 0);
    expect("ts string", "{\"ts\":\"1\",\"values\":{\"seq\":1}}", ROUTE_SHAPE, "", "", 0);
    expect("ts zero", "{\"ts\":0,\"values\":{\"seq\":1}}", ROUTE_SHAPE, "", "", 0);
    expect("extra top key in wrapped", "{\"ts\":1,\"values\":{\"seq\":1},\"x\":2}", ROUTE_SHAPE, "", "", 0);
    expect("flat with ts key", "{\"ts\":1,\"seq\":1}", ROUTE_SHAPE, "", "", 0);
    expect("missing value", "{\"seq\":}", ROUTE_SHAPE, "", "", 0);
    expect("missing colon", "{\"seq\" 1}", ROUTE_SHAPE, "", "", 0);
    expect("trailing comma", "{\"seq\":1,}", ROUTE_SHAPE, "", "", 0);
    expect("not object", "[1,2]", ROUTE_SHAPE, "", "", 0);
    expect("unquoted key", "{seq:1}", ROUTE_SHAPE, "", "", 0);

    // บัฟเฟอร์ไม่พอ ต้องบอก ไม่ใช่ตัดเงียบๆ
    {
        char child[8], own[8];
        size_t cl, ol;
        int64_t ts;
        const char *line = "{\"seq\":123456789}";
        runs++;
        route_result_t r = route_split(line, strlen(line), "m1w_", child, sizeof child, &cl, own, sizeof own, &ol, &ts);
        int ok = r == ROUTE_NO_ROOM;
        printf("%s  small buffer -> no_room\n", ok ? "PASS" : "FAIL");
        if (!ok) fails++;
    }
    // คีย์เกินจำนวน
    {
        char line[2048], child[2048], own[64];
        size_t p = 0, cl, ol;
        int64_t ts;
        line[p++] = '{';
        for (int i = 0; i < ROUTE_MAX_KEYS + 1; i++)
            p += (size_t)snprintf(line + p, sizeof line - p, "%s\"k%d\":1", i ? "," : "", i);
        line[p++] = '}';
        line[p] = '\0';
        runs++;
        route_result_t r = route_split(line, p, "m1w_", child, sizeof child, &cl, own, sizeof own, &ol, &ts);
        int ok = r == ROUTE_TOO_MANY;
        printf("%s  %d keys -> too_many_keys\n", ok ? "PASS" : "FAIL", ROUTE_MAX_KEYS + 1);
        if (!ok) fails++;
    }

    printf("\n%d/%d passed\n", runs - fails, runs);
    return fails ? 1 : 0;
}
