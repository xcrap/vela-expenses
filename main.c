#include "../input.h"
#include "queries.h"  // generated from queries.vel
#include <json-c/json.h>
#include <limits.h>
#include <sqlite3.h>

static const char *upsert(sqlite3 *db) {
    sqlite3_stmt *stmt = NULL;
    int binary = sqlite3_prepare_v2(db, PROBE, -1, &stmt, NULL) == SQLITE_OK &&
                 sqlite3_step(stmt) == SQLITE_ROW;
    sqlite3_finalize(stmt);
    return binary ? UPSERT_BINARY : UPSERT;
}

static int import(sqlite3 *db, const char *data, int n) {
    sqlite3_stmt *stmt = NULL;
    const char *sql = upsert(db);
    int ok = sqlite3_exec(db, SCHEMA, NULL, NULL, NULL) == SQLITE_OK &&
             sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK &&
             sqlite3_bind_text(stmt, 1, data, n, SQLITE_STATIC) == SQLITE_OK &&
             sqlite3_step(stmt) == SQLITE_DONE;
    sqlite3_finalize(stmt);
    stmt = NULL;
    if (!ok || sqlite3_prepare_v2(db, TOTALS, -1, &stmt, NULL) != SQLITE_OK)
        return 0;
    ok = sqlite3_step(stmt) == SQLITE_ROW;
    if (ok) {
        sqlite3_int64 values[4];
        for (int i = 0; i < 4; ++i) values[i] = sqlite3_column_int64(stmt, i);
        ok = sqlite3_step(stmt) == SQLITE_DONE;
        if (ok) printf("[{\"entries\":%lld,\"categories\":%lld,\"total_cents\":%lld,\"largest_cents\":%lld}]\n",
                       values[0], values[1], values[2], values[3]);
    }
    sqlite3_finalize(stmt);
    return ok;
}

int main(int argc, char **argv) {
    if (argc != 4 || strcmp(argv[1], "import")) return 1;
    size_t n;
    char *data = read_text(2, argv + 2, &n);
    if (!data) return 1;
    struct json_tokener *parser = json_tokener_new_ex(128);
    if (!parser || n >= INT_MAX) {
        if (parser) json_tokener_free(parser);
        free(data);
        return 1;
    }
    json_tokener_set_flags(parser, JSON_TOKENER_STRICT);
    struct json_object *root = json_tokener_parse_ex(parser, data, (int)n + 1);
    bool valid = json_tokener_get_error(parser) == json_tokener_success;
    json_object_put(root);
    json_tokener_free(parser);
    sqlite3 *db = NULL;
    int ok = valid && sqlite3_open(argv[2], &db) == SQLITE_OK && import(db, data, (int)n);
    if (!ok) fputs("expense import failed\n", stderr);
    sqlite3_close(db);
    free(data);
    return !ok;
}
