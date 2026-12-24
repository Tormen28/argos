# Reducir el arte del usuario: cuando SÍ y cuando NO

## Lo que se aprendio

El dueño pidió «que se vea bien». Se le ofreció la reducción y aceptó. El resultado: el tablero
optimizado (2.680 tris) se veia **muy diferente** al original — el cristal salia bien porque
su silueta sobrevive a la reducción, pero el tablero (flores, hojas, piedras pequeñas)
perdia todo el detalle.

Reducir 1.156.312 → 2.680 triángulos es una ratio ×432. **Esa es la causa, no un bug del
pipeline.** Con ratios de 20-40x el detalle fino sobrevive; con 400x desaparece.

## Reglas

1. **Preguntar antes de bajar la resolucion de textura.** El contrato del proyecto
   (`lunacia_contract.py`) habla de triángulos y no dice nada de texturas. Bajar 8192² → 1024²
   es una decisión del dueño, no del contrato.
2. **Ofrecer el coste real de la calidad.** «Se pierde resolucion» no es accionable; «tu
   textura va de 8192² a 1024² y eso se nota de cerca, pero subirla a 2048² solo cuesta
   550 KB mas» sí.
3. **No declarar entregado nada sin un render MIRADO.** Si el PNG sale negro o vacio, no
   hay entrega: hay un fallo de captura. Decirlo.
4. **Comparar con el original renderizado antes de juzgar.** Si el original nunca se ha
   visto renderizado, no se puede decir «se ve diferente» — puede ser el encuadre.
5. **Un asset que se quiere «tal cual» se copia tal cual.** Si el dueño dice «este es el,
   úsalo todo, ajústalo a este tablero», la respuesta es integrar el ORIGINAL, no una versión
   reducida. 173 MB no son un problema; una sorpresa visual sí.

## Checklist antes de integrar un asset externo

- [ ] Medir el original (tris, tamano, texturas, peso).
- [ ] Render del ORIGINAL, mirado.
- [ ] Si se reduce: render del reducido, mirado, comparado lado a lado.
- [ ] Decidir el presupuesto con el dueno, con numeros.
- [ ] Verificar que las casillas/coordenadas caen dentro del asset (no asumir).