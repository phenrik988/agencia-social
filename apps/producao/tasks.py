"""Fila do Dashboard para preparar jobs e ligar a GPU."""

from background_task import background


@background(schedule=0)
def executar_lote_task(lote_id):
    from .services import executar_lote

    executar_lote(lote_id)
