<?php
// Vitrine de achados em /achados: mostra os arquivos que o robô gera no GitHub (pasta docs) e guarda uma cópia.
// Se o GitHub falhar, continua servindo a última cópia boa. Só toca na pasta "cache" ao lado deste arquivo.
const ORIGEM = 'https://raw.githubusercontent.com/vozzisolucoesdigitais/robo-achados/main/docs/';
const PAGES  = 'https://vozzisolucoesdigitais.github.io/robo-achados/';
const TIPOS  = ['html' => 'text/html; charset=utf-8', 'xml' => 'application/rss+xml; charset=utf-8', 'jpg' => 'image/jpeg'];

$arq = (string)($_GET['f'] ?? '');
if ($arq === '') $arq = 'index.html';
if (!preg_match('#^(index\.html|feed\.xml|p/[0-9a-f]{10}\.html|img/[A-Za-z0-9_-]+\.jpg)$#D', $arq)) {
    http_response_code(404);
    exit('Página não encontrada.');
}
$ext = pathinfo($arq, PATHINFO_EXTENSION);
$validade = $ext === 'jpg' ? 30 * 86400 : 600;   // fotos: 30 dias; páginas: 10 minutos
$dir = __DIR__ . '/cache';
$copia = $dir . '/' . str_replace('/', '_', $arq);

if (!is_file($copia) || time() - filemtime($copia) > $validade) {
    $c = curl_init(ORIGEM . $arq);
    curl_setopt_array($c, [CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 15, CURLOPT_CONNECTTIMEOUT => 5,
                           CURLOPT_USERAGENT => 'vitrine-achados']);
    $corpo = curl_exec($c);
    $codigo = curl_getinfo($c, CURLINFO_RESPONSE_CODE);
    if ($codigo === 200 && is_string($corpo) && $corpo !== '') {
        if (!is_dir($dir)) @mkdir($dir, 0755, true);
        $tmp = tempnam($dir, 'tmp');
        if ($tmp !== false && file_put_contents($tmp, $corpo) !== false) {
            chmod($tmp, 0644);
            rename($tmp, $copia);
        }
    } elseif ($codigo === 404) {
        @unlink($copia);                          // produto saiu da vitrine
        http_response_code(404);
        exit('Esta oferta saiu do ar. <a href="/achados/">Ver as ofertas de hoje</a>');
    } elseif (is_file($copia)) {
        @touch($copia, time() - $validade + 60);  // GitHub fora: usa a cópia e tenta de novo em 1 minuto
    }
    clearstatcache();
}
if (!is_file($copia)) {
    http_response_code(503);
    header('Retry-After: 60');
    exit('Vitrine em atualização. Tente de novo em um minuto.');
}
$corpo = file_get_contents($copia);
if ($ext === 'html') $corpo = str_replace(PAGES, '/achados/', $corpo);   // fotos vêm do próprio site
header('Content-Type: ' . TIPOS[$ext]);
header('Cache-Control: public, max-age=' . ($ext === 'jpg' ? 86400 : 300));
echo $corpo;
