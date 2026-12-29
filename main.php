<?php
declare(strict_types=1);
// The benchmark writes these constants from queries.vel into its temporary build tree.
require __DIR__ . '/queries.php';
require __DIR__ . '/../input.php';

if ($argc !== 4 || $argv[1] !== 'import') {
    reject("usage: expenses import DATABASE FILE.json");
}
$data = readText([$argv[0], $argv[3]]);
if (!json_validate($data, 128)) {
    reject("invalid JSON");
}
try {
    $db = new Pdo\Sqlite('sqlite:' . $argv[2]);
    try {
        $binary = $db->query(PROBE)->fetchColumn() !== false;
    } catch (PDOException) {
        $binary = false;
    }
    $db->exec(SCHEMA);
    $db->prepare($binary ? UPSERT_BINARY : UPSERT)->execute([$data]);
    $summary = $db->query(TOTALS)->fetchAll(PDO::FETCH_ASSOC);
    echo json_encode($summary, JSON_THROW_ON_ERROR), "\n";
} catch (Throwable $error) {
    reject($error->getMessage());
}
