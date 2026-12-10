# IgorSurface + IgorPattern

Plugins gratuitos para **Autodesk Fusion** e **SolidCraft** (beta):

- **IgorSurface**: transforma scans 3D e malhas STL em geometria CAD editável.
- **IgorPattern**: aplica furos, rebaixos e relevos em padrão, em faces planas e curvas.

Feito por [@igor3dprint](https://www.instagram.com/igor3dprint/) · [Curso de modelagem e impressão 3D](https://hotmart.com/pt-br/club/igor3dprint)

![IgorSurface e IgorPattern](docs/capa.png)

## Instalar (Windows, o jeito fácil)

1. Baixe o **[IgorPlugins-Setup.exe](../../releases/latest)** na última versão.
2. Feche o Fusion ou o SolidCraft.
3. Abra o instalador e clique em **Instalar no Fusion** ou **Instalar no SolidCraft**. Se o Windows avisar, use *Mais informações > Executar assim mesmo* (o exe não é assinado).
4. **No Fusion:** Utilities > Add-Ins (Shift+S) > aba Add-Ins > **IgorSurface** e **IgorPattern** > Run (marque *Run on Startup*).
   **No SolidCraft:** abra o programa e os botões já aparecem na faixa.

### Atualizações

A partir da versão 1.3.1, os plugins avisam sozinhos quando sai versão nova:

- **Fusion:** ao abrir, aparece a pergunta *Atualizar agora?*. Aceite e reabra o Fusion.
- **SolidCraft:** em *Preferences > Plugins*, aparece o botão **Update** no cartão de cada plugin.

A checagem é feita uma vez por dia, só consulta as Releases deste repositório e não envia nada seu. Quem tem a 1.3.0 ou anterior precisa rodar o instalador novo uma última vez, com o programa fechado.

<details>
<summary>Instalação manual (Mac ou sem o .exe)</summary>

**Fusion:** baixe o `IgorPlugins-Fusion.zip` da última versão e copie as pastas `IgorSurface` e `IgorPattern` para:
- Windows: `%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\`
- Mac: `~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns/`

**SolidCraft:** os três pacotes `.zip` estão na pasta [SolidCraft](SolidCraft). Instale cada um pelo próprio SolidCraft e aprove as permissões.
</details>

## IgorSurface no Fusion

![Ferramentas](docs/icons.png)

| Ferramenta | Para quê |
|---|---|
| **Scan** (menu) | Importar scan (STL/OBJ/PLY), preparar (reduzir), alinhar, achar o plano de simetria |
| **Malha Manual** | Desenhe sobre a peça: pontos, linhas retas, curvas que andam lisas por cima da malha, e faces automáticas. Vira esboço |
| **CriarAuto** | Clique numa face: ela é reconhecida (plano, cilindro, esfera, cone) e vira esboço, com furos. Diz "não reconheci" em vez de chutar |
| **Ajustar Superfície** | Ajusta plano/cilindro/esfera/cone à região clicada e cria a superfície |
| **Plano de Corte** | Escolha um plano, arraste a seta e gire: o corte da malha inteira aparece ao vivo. OK cria os esboços em *Plano de corte > Corte manual N* |
| **Sombra** | Escolha um plano: a malha inteira é projetada nele e vira o contorno externo (retas e arcos), sempre por fora da peça, com folga ajustável. Bom para caixa, espuma ou berço. Pode extrudar na espessura da peça |
| **Auto Transição** | Clique num grupo de cortes: faz o loft pelos esboços na ordem 1, 2, 3... |
| **Mapa de Desvio** | Pinta a malha pela distância até o CAD (só enquanto a janela está aberta) |
| **IgorOrganizer** | Um clique: cada corpo vira componente com o próprio nome |
| **IgorSave** | Salva .3mf + .f3d juntos |

### Modos da Malha Manual

![Modos](docs/modes.png)

- **Pontos**: clique cria, clique no ponto apaga, arraste move.
- **Linhas**: clique ponto após ponto; o mesmo ponto 2x encerra.
- **Curva**: como Linhas, mas a linha anda lisa por cima da peça; cada sequência vira uma spline só.
- **Superfície**: clique numa face (plano, chanfro, dentro/fora de cilindro) e ela vira esboço.
- **Pausa**: cliques não fazem nada. **Tab** troca de modo.

Tudo que o plugin cria vai em componentes próprios; ele nunca altera seus corpos.

## IgorPattern

![IgorPattern](docs/igorpattern.png)

Escolha a face e o padrão: **círculo**, **seu próprio esboço**, **tijolo** (fileiras deslocadas) ou **Voronoi**. O resultado pode ser furo, rebaixo ou relevo.

As imagens acima são da versão SolidCraft, que segue o padrão sem quebra pelos cantos arredondados e tem uma saída própria para impressão 3D em formas livres.

## IgorSurface no SolidCraft (beta)

![IgorSurface no SolidCraft](docs/solidcraft.png)

Requer o SolidCraft (testado nas versões 0.58.0 e 0.60.1). É beta, então saiba antes:

- Os testes foram feitos com scans **simulados**; ainda falta validar com scans reais.
- STL muito fino pode travar no **Alinhar**: exporte em qualidade padrão.
- O **Auto Loft** recusa scan com ruído e furos na base.

Achou um problema? [Abra uma issue](../../issues) com a peça, se puder.

## Regras de uso

- Grátis, inclusive para uso comercial.
- **Usou em vídeo, live, curso ou post? Cite [@igor3dprint](https://www.instagram.com/igor3dprint/) na descrição.** É a única condição.

## Desenvolvimento

- Fusion: Python puro (sem numpy), código completo em `IgorSurface/` e `IgorPattern/`. Unidades internas em cm.
- `IgorSurface/lib/` = matemática testável sem Fusion. `IgorSurface/commands/<ferramenta>/entry.py` = um comando cada.
- SolidCraft: aqui ficam os pacotes compilados (`SolidCraft/*.zip`) e as [licenças das bibliotecas usadas](SolidCraft/THIRD-PARTY.md). O código-fonte dessa versão ainda não foi publicado.
- Testes: `for t in tests/test_*.py; do python $t; done` (rodam no CI a cada push).
- Instalador: `installeruild.bat` gera `dist\IgorPlugins-Setup.exe` (Python + PyInstaller).
- Pull requests e [issues](../../issues) são bem-vindos.

## Licença

[MIT com atribuição em vídeos](LICENSE): use, modifique e distribua à vontade, citando @igor3dprint quando aparecer em conteúdo publicado.
