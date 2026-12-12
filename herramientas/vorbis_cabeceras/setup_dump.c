/* setup_dump: escribe los tres encabezados Vorbis (identificacion, comentario y setup) que produce la libvorbis
 * con la que se compila, SIN codificar audio. Sirven como «donadores fabricados» para reconstruir el principio de
 * un Ogg cuyo setup no tiene donador (documentacion/LLAVES_MUSICA.md, herramientas/vorbis_cabeceras/LEEME.md).
 *
 *   setup_dump <carpeta>                                barrido: 1-2 canales x 8 frecuencias x calidad -0,20..1,00
 *   setup_dump <carpeta> <canales> <frecuencia> <calidad x 100>       una sola configuracion (p. ej. 1 44100 40)
 *
 * Por cada configuracion que la libvorbis acepta escribe, en <carpeta>:
 *   c<canales>_<frecuencia>_q<calidad x 100>.id.bin      paquete de identificacion (tipo 1)
 *   c<canales>_<frecuencia>_q<calidad x 100>.cm.bin      paquete de comentario (tipo 3, sin etiquetas)
 *   c<canales>_<frecuencia>_q<calidad x 100>.setup.bin   paquete de setup (tipo 5): codebooks, pisos, residuos, mapeos, modos
 *
 * Es exactamente lo que hace un codificador al empezar: vorbis_encode_init_vbr + vorbis_analysis_headerout.
 * La calidad se pasa como (calidad x 100) / 100.0f, igual en el barrido y en el modo de una configuracion, para que
 * el float que recibe la libvorbis sea el mismo. Compilar contra la libvorbis oficial: compilar_setup_dump.bat.
 * Licencia: la del repositorio (AGPL-3.0). La libvorbis y la libogg son de Xiph.Org (BSD) y no se versionan.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vorbis/vorbisenc.h>

static int write_packet(const char *folder, int ch, long rate, int qi, const char *kind, const ogg_packet *p) {
  char name[1024];
  FILE *f;
  sprintf(name, "%s/c%d_%ld_q%d.%s.bin", folder, ch, rate, qi, kind);
  f = fopen(name, "wb");
  if (!f) { fprintf(stderr, "no se pudo escribir %s\n", name); return 1; }
  fwrite(p->packet, 1, (size_t)p->bytes, f);
  fclose(f);
  return 0;
}

static int dump(const char *folder, int ch, long rate, int qi) {
  vorbis_info vi; vorbis_comment vc; vorbis_dsp_state vd; vorbis_block vb;
  ogg_packet id, cm, setup;
  int errors = 0;
  vorbis_info_init(&vi);
  if (vorbis_encode_init_vbr(&vi, ch, rate, qi / 100.0f)) { vorbis_info_clear(&vi); return -1; }
  vorbis_comment_init(&vc);
  vorbis_analysis_init(&vd, &vi);
  vorbis_block_init(&vd, &vb);
  vorbis_analysis_headerout(&vd, &vc, &id, &cm, &setup);
  errors += write_packet(folder, ch, rate, qi, "id", &id);
  errors += write_packet(folder, ch, rate, qi, "cm", &cm);
  errors += write_packet(folder, ch, rate, qi, "setup", &setup);
  vorbis_block_clear(&vb); vorbis_dsp_clear(&vd); vorbis_comment_clear(&vc); vorbis_info_clear(&vi);
  return errors;
}

int main(int argc, char **argv) {
  static const long rates[] = {8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000};
  int ch, r, qi, written = 0, errors = 0, result;
  if (argc != 2 && argc != 5) {
    fprintf(stderr, "uso: setup_dump <carpeta> [<canales> <frecuencia> <calidad x 100>]\n");
    return 2;
  }
  if (argc == 5) {
    result = dump(argv[1], atoi(argv[2]), atol(argv[3]), atoi(argv[4]));
    if (result < 0) { fprintf(stderr, "la libvorbis no acepta esa configuracion\n"); return 1; }
    return result ? 1 : 0;
  }
  for (ch = 1; ch <= 2; ch++)
    for (r = 0; r < 8; r++)
      for (qi = -20; qi <= 100; qi += 5) {
        result = dump(argv[1], ch, rates[r], qi);
        if (result >= 0) { written++; errors += result; }
      }
  printf("%d configuraciones\n", written);
  return errors ? 1 : 0;
}
