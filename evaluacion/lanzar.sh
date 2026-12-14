#!/bin/bash
# Lanza la evaluación integral en segundo plano: sigue corriendo aunque se cierre la sesión SSH.
# Uso: bash lanzar.sh                 (todos los bloques: A, R, B, C, D, E, F y G; unas 2 h 45 min)
#      bash lanzar.sh --bloques D,E   (solo algunos)
cd "$(dirname "$0")" || exit 1
if pgrep -f "python3 ejecutar.py" > /dev/null; then
    echo "Ya hay una evaluación en marcha. Para seguirla: tail -f ~/coriot_ia/data/evaluacion/integral_*/progreso.log"
    exit 1
fi
export EVAL_SALIDA="$HOME/coriot_ia/data/evaluacion/integral_$(date +%Y%m%d_%H%M)"
mkdir -p "$EVAL_SALIDA"
setsid nohup python3 ejecutar.py "$@" > "$EVAL_SALIDA/consola.log" 2>&1 < /dev/null &
sleep 5
echo "Evaluación lanzada en segundo plano (proceso $!)."
echo "Resultados en: $EVAL_SALIDA"
echo
echo "Para ver el progreso (Ctrl+C para dejar de mirarlo; la evaluación sigue):"
echo "  tail -f $EVAL_SALIDA/progreso.log"
echo
tail -n 20 "$EVAL_SALIDA/progreso.log" 2>/dev/null || tail -n 20 "$EVAL_SALIDA/consola.log"
