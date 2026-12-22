# Plano — Editor gráfico para OpenDSS (Python 3.13 + PyQt6), fidelidade 1:1

## Contexto

Construir para o OpenDSS o que o ATPDraw é para o ATP: editor e visualizador gráfico em que **o OpenDSS é a fonte única de verdade** do modelo elétrico. Nada de motor próprio, de listas de propriedades escritas à mão ou de subconjunto simplificado. Os circuitos exportados devem rodar no OpenDSS convencional, e o ciclo importar → editar → exportar deve ser sem perdas. A pasta `Beta` ainda não tem código da aplicação: só as árvores de referência `OpenDSS-master\` e `dss_capi-master\`.

## Achados que determinam a arquitetura

- **Motor real: OpenDSS oficial EPRI 11.0.0.1**, que é a DLL embutida no `py-dss-interface 2.3.0` e também a instalada em `C:\Program Files\OpenDSS\x64`.
  - `OpenDSS-master\` é um **espelho não oficial da v7.7 (2017)**. Faltam classes, como AutoTrans, WindGen, Generic5, DynamicExp e pyControl, e a classe Line tem 35 propriedades contra 42 na v11. Serve **apenas como referência semântica**: parser, efeitos colaterais, Save.
  - `dss_capi-master\` (DSS C-API 0.14, base OpenDSS 9.8) tem metadados tipados ricos, mas diverge da v11. Usaremos só como **fonte offline de dicas de tipo**.
- **Metadados obtidos em tempo de execução da DLL 11** (verificado):
  - 54 classes. A categoria vem de `parent_class_name` (`TPDClass`, `TPCClas`, `TControlClass`, `TMeterClass`, `Generic Object`).
  - Para cada objeto: nomes ordenados das propriedades, texto de ajuda (unidades e enumerações vêm em prosa) e valor corrente.
  - 136 comandos e 150 opções de `Set`, com textos de ajuda.
  - **O parser nativo está exposto** (`parser.cmd_string`, `parser_next_param`, `parser_str_value`) e tokeniza exatamente como o motor.
- **O que o motor NÃO oferece:**
  - tipos, unidades e valores padrão estruturados (padrões só criando um objeto novo num circuito de rascunho, e alguns dependem do contexto);
  - eventos de alteração do modelo;
  - proveniência dos objetos (em que arquivo e linha cada um foi criado);
  - retenção do texto do script.
  - Além disso, `Save Circuit` perde informação: reformata valores, ignora elementos desabilitados e descarta comentários e estrutura.
- **Desempenho em processo** (IEEE 8500 nós: 4876 barras, 6103 elementos):

  | Operação | Tempo |
  |---|---|
  | `compile` | 0,13 s |
  | `solve` | 0,08 s |
  | Ler as 42 propriedades de 3703 linhas (155 mil chamadas) | 0,30 s |

  Cada chamada custa cerca de 2 µs, então **um motor fora do processo precisa agrupar as consultas no lado do servidor**.
- **Cuidados com o `py-dss-interface`:**
  - `DSS()` executa `os.chdir`.
  - `text()` codifica em ASCII, o que quebra caminhos com acentos como "Área de Trabalho".
  - `Compile` muda o diretório corrente do processo.
  - É obrigatório usar `allow_forms=0`.
  - A DLL é um único motor global por processo.
- **Semânticas que o código precisa respeitar** (fontes: `ExecHelper.pas` `DoRedirect`, `ExecCommands.pas:488-587`, `ParserDel.pas`, `Line.pas`, `Transformer.pas`, `Load.pas`):
  - comandos e propriedades aceitam abreviação, valendo o primeiro prefixo que casar;
  - parâmetros posicionais;
  - `More`/`~`;
  - `class.obj.prop=` e `prop=v` aplicado sobre o objeto ativo;
  - `New` de um objeto que já existe vira edição;
  - `Like=` copia os valores;
  - LineCode é copiado no momento da atribuição;
  - `wdg=` do Transformer;
  - tipo de especificação da Load (kW/kvar/pf);
  - BatchEdit faz busca por regex;
  - `/*` só é reconhecido na coluna 1;
  - Redirect restaura o diretório e Compile não;
  - a lista de barras contém só barras de elementos habilitados;
  - BusCoords ignora barras desconhecidas.

## Decisões confirmadas

1. **Motor:** OpenDSSDirect.dll oficial 11.x como motor único, atrás de uma interface `EngineBackend`, o que permite trocar de backend no futuro. Só Windows.
2. **Layout:** arquivo lateral `<master>.dssdraw.json` (vistas, posições esquemáticas, orientação, estilos). As coordenadas reais e geográficas continuam nos `.dss` (BusCoords, LatLongCoords, GISCoords).
3. **Primeiro marco:** fatia vertical "abrir e simular" antes da edição livre.
4. **Interface em inglês com i18n do Qt** (`tr()` e arquivos `.ts`). Nomes de classes e propriedades ficam sempre os originais.

## Princípios invariantes

1. **Os arquivos `.dss` são o modelo persistente canônico.** Ficam numa árvore sintática concreta (CST) sem perdas: bytes, comentários e estrutura de Redirect/Compile. O motor é a autoridade semântica; a cena é só uma vista.
2. **Dois motores.**
   - **Motor M (modelo)** = reexecução do documento, e nunca resolve, porque a solução altera taps, capacitores e chaves.
   - **Motor S (estudo)** = reconstruído a partir de uma revisão do documento para cada estudo. Guarda o estado resolvido e os resultados.
   - O painel de propriedades mostra o valor **Definido** (de M) e o **Operacional** (de S).
3. **Nenhum cálculo elétrico em Python.** Só conversão e agregação das saídas do motor; métricas derivadas, como VUF = |V2|/|V1|, são rotuladas como tal.
4. **Nenhuma lista de propriedades escrita à mão.** Tudo vem do schema introspectado. A camada curada é mínima e testada contra o motor: entrada obsoleta faz o teste falhar.
5. **Fio não é objeto.** Cada conexão desenhada é a especificação de barra de um terminal (`bus.n1.n2…`).

## Arquitetura — pacote `dssdraw` (nome provisório)

Estrutura na raiz de `Beta\`: `pyproject.toml`, `src\dssdraw\`, `tests\`, `tools\`. As árvores de referência ficam intocadas. Só `viz` e `ui` importam Qt; os workers nunca importam.

```
src/dssdraw/
  engine/    protocol.py (dataclasses picláveis, TopologySnapshot em arrays CSR)
             backend.py  EngineBackend(ABC): run_statements, topology, read_props, results,
                         dump_state, command, probe_schema
             ddll.py     ctypes DSSPut_Command(bytes), captura de erros, controle de cwd e globais
             worker_main.py (laço do processo, sem Qt) · client.py (futures + ponte de sinais Qt,
             detecção de queda e reinício) · pool.py (papéis MODEL/STUDY/PROBE/VERIFY, processos
             reservas aquecidos) · inproc.py (backend em processo para testes)
  dsl/       lexer.py (linhas, ! //, pares de aspas, /* na col. 1, bytes crus) · cst.py ·
             resolve.py (abreviações, posicionais, objeto ativo, alvos de BatchEdit) ·
             writer.py (formatação de valor, array e matriz, conferida pelo parser nativo)
  schema/    model.py (ClassInfo, PropertyInfo: index, name, help, default, default_kind, kind,
             enum, unit, ref_classes, roles; CommandInfo; OptionInfo) · probe.py · infer.py ·
             registry.py (cache por hash da DLL) · curated/*.toml · hints.toml
  project/   document.py (árvore de includes, arquivos, codificação) · provenance.py ·
             planner.py (intenção → TextEdits + inversos) · transactions.py (Intent, UndoStack) ·
             sync.py (decisão de caminho, ModelDelta) · sidecar.py · assets.py (arquivos referenciados)
  model/     circuit.py (espelho em estrutura de arrays numpy) · topology.py · delta.py
  layout/    schematic.py (árvore arrumada a partir das fontes) · geo.py (pyproj) · coords.py
  sim/       studies.py (StudySpec → comandos) · runner.py
  results/   store.py (versionado pela revisão do documento) · extract.py · monitors.py · mapping.py
  io/        importer.py · exporter.py (como está / achatado / normalizado tipo "Save Circuit")
  viz/       scene.py · layers/ (Bus, Branch, Symbol, Annotation, Overlay, Selection) · symbols.py ·
             styles.py · spatial.py (índice em grade, seleção por clique) · tools/ (select, pan,
             place, connect, move, lasso)
  ui/        main_window · canvas_view · library · explorer (QAbstractItemModel preguiçoso) ·
             property_panel (editores genéricos por PropertyInfo.kind) · script_editor · console ·
             results · messages · charts
tools/       corpus_runner.py · capi_hints.py · qualify_fastpath.py
tests/       unit/ engine/ compat/ gui/ perf/
```

## Mecanismos centrais

### 1. Motor em processos isolados (`engine/`)

- **Workers.** Cada worker é um processo `multiprocessing` (spawn) que carrega a DLL. Na inicialização ele:
  - fixa a frequência base e o caminho de dados;
  - define `Set Editor=` com um valor inofensivo;
  - verifica e isola o registro `HKCU\Software\OpenDSS`.
- **Pool aquecido.** Toda reconstrução usa um processo novo do pool, porque estado global sobrevive ao `Clear`. Cancelar um solve longo = matar o worker S.
- **Comandos.** `DSSPut_Command` é chamado via ctypes com os **bytes crus da linha**, sem transcodificação.
- **py-dss-interface.** Continua sendo usado dentro do worker só para conversão de arrays; o cwd é restaurado depois do construtor.
- **Consultas.** Cada consulta é uma RPC que retorna uma tabela inteira (arrays numpy, pickle protocolo 5; acima de 16 MB, `shared_memory`).
- **Versão da DLL.** O caminho é configurável (padrão: a DLL embutida). Caminho, versão e SHA-256 ficam gravados no projeto, com aviso se não baterem.

### 2. Importação: replayer próprio, linha a linha (`dsl/`, `io/importer.py`)

- **Clone exato de `DoRedirect`.** Nós mesmos lemos os arquivos (Master, Redirect, Compile) e reproduzimos:
  - resolução de caminho relativo ao diretório corrente;
  - tentativa automática de `.dss`;
  - mudança de diretório: Compile não volta, Redirect volta;
  - blocos `/*` com estado por arquivo.
- **Proveniência por instrução.** Cada linha física vira uma instrução enviada ao motor, o que gera a proveniência (arquivo:linha → objetos e propriedades) e diagnósticos por linha.
- **Dois perfis de execução.**
  - *Fiel:* executa tudo.
  - *Modelo:* pula ações (Solve, Show, Plot, Export, Save…) e roda `MakeBusList` no fim.
  - Uma tabela curada classifica os 136 comandos; comando sem categoria faz o teste falhar.
- **Instruções opacas.** Após cada instrução, o worker informa a classe e o objeto ativos. Se isso divergir da resolução estática, a instrução é marcada *opaca*: nunca é editada no lugar, e qualquer edição que a envolva força reconstrução.
- **Modo só-script.** Scripts não suportados (vários `New Circuit`, `Clear` no meio, duplicatas com `AllowDuplicates`) abrem com editor de texto e execução, mas sem edição gráfica. Nada é perdido.

### 3. Schema dinâmico (`schema/`), em cache por hash da DLL

- **L0 — introspecção.**
  - Classes, categorias, propriedades ordenadas, ajuda e comandos/opções com ajuda.
  - Valores padrão sondados em circuitos de rascunho novos, em pelo menos dois contextos (50/60 Hz; com e sem PV, Storage e LoadShape; nomes de barra diferentes). A sondagem classifica cada padrão em **estático**, **dependente de contexto** ou **derivado**; a interface só afirma o padrão quando ele é estático.
- **L1 — inferência.**
  - Forma do valor: escalar, array, matriz, string ou booleano.
  - Enumerações extraídas da ajuda (`{A|B}`, "One of: …").
  - Unidades extraídas da ajuda.
  - Referências a objetos, validadas por tentativa no worker PROBE.
- **Dicas da DSS C-API.** `tools/capi_hints.py` lê as declarações Pascal de `dss_capi-master\src\**` (`PropertyType`, a classe-alvo em `PropertyOffset2`, flags de unidade, spec-sets) e gera `hints.toml`. As dicas são casadas por classe e nome, sem diferenciar maiúsculas.
- **L2 — camada curada mínima** (`curated/*.toml`): papéis gráficos (propriedades de terminal como bus1, bus2, buses, bus), grupos de efeito colateral e spec-sets, regras de "inserir antes de" (impedâncias antes de `units`) e categorias de comando. A L2 prevalece sobre as demais camadas.
- **Validação.** Teste falha se a L2 citar classe ou propriedade que não exista no motor vivo.

### 4. Proveniência e política de escrita das edições (`project/provenance.py`, `planner.py`)

- **Índices.**
  - objeto → instruções;
  - (objeto, propriedade) → instruções que a escrevem, na ordem de execução;
  - grafo de referências: Like, LineCode/XfmrCode/Geometry/Spacing/Wire, element=, DERList…;
  - alvos de BatchEdit, recalculados com `re.search` sobre os nomes existentes naquele momento;
  - conjunto de instruções opacas.
- **Regra do último escritor.** Edita-se o token que escreveu a propriedade por último. Uma propriedade nova é anexada ao fim da instrução, levando o contexto junto (ex.: `wdg=2 kV=4.16`).
- **Escritor de vários objetos** (BatchEdit ou curinga). O usuário escolhe "editar todos os N" ou "só este objeto"; neste caso entra um `Edit Class.obj prop=v` logo depois.
- **Arquivos fora da raiz do projeto** são somente leitura; edições viram instruções de sobrescrita após o Redirect correspondente.
- **`@var` e expressões RPN** são preservadas; trocar por um literal exige confirmação.
- **Objetos novos** vão para um arquivo do projeto, após a última instrução da mesma classe, depois de tudo que referenciam e antes dos comandos finais (CalcVoltageBases, BusCoords, primeiro Solve).
- **Conferência pelo parser.** Todo valor escrito é re-tokenizado pelo parser nativo e precisa voltar idêntico, senão o plano é rejeitado. Depois de aplicar, o valor é relido do motor; se divergir, aparece "sobrescrito por arquivo:linha" ou "normalizado".
- **Copiar** reproduz os tokens do objeto com as barras remapeadas, reconstrói, compara com a origem e acrescenta tokens explícitos para o que divergir.
- **Excluir** verifica dependentes (Like, referências, controles e medidores) e oferece cascata, limpar as referências ou cancelar.
- **Desabilitar** = `enabled=false` no lugar.

### 5. Transações, sincronização e desfazer (`transactions.py`, `sync.py`)

**Intenções:** `SetProperty`, `SetTerminal`, `Create`, `Delete`, `Rename`, `SetOption`, `RawText`, `ConsoleStmt`, `Layout` (esta só mexe no arquivo lateral).

**Pipeline de cada transação:**

1. Planejar os TextEdits e seus inversos.
2. Aplicar na CST, reanalisando só as linhas tocadas.
3. Atualizar a proveniência.
4. Decidir o caminho.
5. Sincronizar o motor.
6. Verificar a intenção.
7. Confirmar: `doc_rev++`, entrada na pilha de desfazer, S marcado como desatualizado (resultados esmaecidos) e emissão de um `ModelDelta`.

**Escolha do caminho:**

- **A reconstrução é o padrão.** Um worker novo reexecuta o documento no perfil *modelo* e é trocado por M; o M antigo segue respondendo leituras enquanto isso.
- **O caminho incremental** (um `Edit` no fim) só é permitido se todas as condições valerem:
  - o alvo é de objeto único e não opaco;
  - os tokens mudados são os últimos daquele objeto;
  - o par (classe, propriedade) está na `FastPathTable` qualificada offline;
  - não há dependentes no momento da definição;
  - a revisão de M confere.
- **Exemplos de por que o incremental é perigoso:**
  - Em `New Load.x kW=10 kvar=5`, mandar `Edit kW=20` muda kvar para 10, porque mantém o fp.
  - Editar um LineCode não chega às linhas já definidas com ele.
  - `wdg`, `windings`, `like`, `phases`, `linecode`, `geometry`, `spacing` e `units` nunca são incrementais.

**Atomicidade e desfazer:**

- Se uma edição feita pela interface gerar erro no motor, os inversos são aplicados e o motor é ressincronizado.
- Desfazer e refazer reaplicam os TextEdits pelo mesmo pipeline; o motor nunca "desfaz".
- Edições repetidas no mesmo alvo em até 500 ms viram uma só entrada.
- Há uma fila única de transações, e pedidos de reconstrução são colapsados.
- Verificador de consistência (modo depuração e testes): um worker VERIFY reexecuta o documento, e o `dump_state()` dele tem que ser igual ao de M.

### 6. Modelo gráfico (`viz/`, `layout/`)

- **Classificação pelas conexões reais.** Usa os terminais informados pelo motor (`bus_names`, `node_order`), não o nome da classe. Um terminal todo no nó 0, ou na mesma barra do outro terminal, é tratado como derivação (shunt): Capacitor, Reactor, Fault e Vsource em derivação; capacitor série vira ramo.
- **Representação.**
  - **Barra:** barramento com uma porta por nó usado; o nó 0 aparece como terra.
  - **Ramo de 2 terminais:** aresta, com chaves no meio.
  - **Elemento de N terminais** (Transformer, AutoTrans, UPFC, GIC*): um símbolo com N alças por enrolamento, indicando a conexão (estrela, triângulo, auto) e o neutro.
  - **Elementos PC:** símbolo ligado à barra por um toco.
  - **Controles e medidores:** selos no terminal referenciado, com linha tracejada até o objeto monitorado.
- **Ferramenta Conectar.** Arrastar de uma alça para uma barra, um terminal ou o vazio (o vazio cria uma barra nova).
  - Ao soltar, abre um seletor de nós com o padrão do OpenDSS (fases em 1..n, condutores extras no 0) e fichas de fase para terminais mono e bifásicos.
  - Mantido o padrão, escreve-se o nome da barra puro; caso contrário, `bus.n1.n2…`.
  - O desenho final usa o `node_order` devolvido pelo motor.
- **Edição por enrolamento:** altera o elemento do array `buses=[..]` ou o token após o `wdg=` correto, ou anexa `wdg=k bus=…`.
- **Dividir linha:** numa só transação, cria a barra, edita `bus2` e cria o segundo trecho com o comprimento dividido.
- **Codificação visual.**
  - Fases: espessura e marcas de fase.
  - Nível de tensão: paleta por `kVBase`.
  - Estado: terminal aberto com traço interrompido, desabilitado esmaecido, ilhado em fúcsia.
  - Resultados: seguem a semântica de `DSSPlot.pas` (pu mínimo vs NormalMinVolts/EmergMinVolts, %NormAmps, espessura por potência, setas pelo sinal da potência no terminal 1).
- **Vistas.**
  - **Esquemática:** layout de árvore arrumada (Buchheim, O(n)) a partir das fontes.
  - **Geográfica:** pyproj quando as coordenadas forem lat/long; caso contrário, plano.
  - Mover uma barra na vista geográfica edita a linha dela no arquivo de coordenadas; nunca se apagam linhas que não criamos.
  - Barras só de elementos desabilitados aparecem como "barras virtuais" esmaecidas.

### 7. Renderização em escala (10 mil a 100 mil elementos)

- **Sem um `QGraphicsItem` por elemento.**
  - Cada camada é um item próprio que desenha só o subconjunto visível, em lote (`drawLines`, `QPainterPath` em cache por ladrilho).
  - De longe, ladrilhos rasterizados em cache. Símbolos e rótulos só aparecem acima de limiares de pixel.
  - A sobreposição de resultados só recolore arrays de índices.
- **Seleção por clique:** índice em grade numpy + distância ponto-segmento vetorizada. Itens Qt reais só nas camadas de seleção, hover e edição.
- **Modelo do cliente:** estrutura de arrays numpy, leitura preguiçosa de propriedades e explorador preguiçoso com busca por proxy.
- **Orçamentos, cobrados por testes de desempenho:**

  | Operação | Orçamento |
  |---|---|
  | Abrir o 8500 | ≤ 3 s |
  | Abrir 100 mil | ≤ 10 s |
  | Pan/zoom | ≥ 30 fps |
  | Seleção por clique | ≤ 30 ms |
  | Painel de propriedades | ≤ 100 ms |
  | Reconstrução assíncrona | ≤ 3 s |
  | Atualização da sobreposição | ≤ 500 ms |

### 8. Simulação e resultados (`sim/`, `results/`)

- **Estudos.** Um `StudySpec` gera os comandos nativos: Set mode (snapshot, daily, yearly, duty, dynamics, faultstudy, harmonics…), opções e Solve. Tudo roda em S.
- **Resultados extraídos em lote:**
  - tensões por nó e em pu;
  - correntes e potências por terminal e fase;
  - perdas;
  - componentes de sequência;
  - carregamento (%NormAmps);
  - registros de EnergyMeter;
  - ByteStream dos Monitors.
- **Armazenamento:** um ResultStore versionado pela revisão do documento.
- **Visualização:** sobreposições no diagrama, dicas interativas e gráficos (matplotlib atrás de uma interface `ChartBackend`): perfil de tensão (zonas de EnergyMeter), séries temporais, curvas.

### 9. Console e editor de script

- **Console.** Comandos de consulta e ação vão para S, com captura dos arquivos de `Show`. Comandos que alteram o modelo viram `ConsoleStmt`, anexados a um "diário do console" no documento; por isso podem ser desfeitos e são exportados.
- **Editor de script.** A CST é a verdade. O buffer é confirmado por ociosidade de 1 s, perda de foco ou Ctrl+S, como transação `RawText` com reconstrução e diagnósticos por linha. As ferramentas gráficas ficam bloqueadas enquanto houver texto não confirmado.

## Roteiro incremental

| Marco | Conteúdo | Pronto quando |
|---|---|---|
| **M0** Base do motor | `pyproject`, `git init` (sem commits até você pedir), worker e pool, ctypes com bytes, isolamento de cwd e globais, verificação do registro, clone de `DoRedirect`, `StateDump`, sondas (Show/Plot/Export com forms off, APIs em lote, erros, BOM, queda e reinício) | Execução nativa `Compile` ≡ nosso replay (StateDump idêntico) em todo o corpus; matar e reiniciar demonstrado |
| **M1** DSL e importação (sem interface) | Lexer, CST, resolvedor, proveniência conferida com o motor, árvore de includes, assets, codificações | Importar e salvar é idêntico byte a byte; tokens iguais aos do parser nativo; nenhuma instrução opaca sem explicação |
| **M2** Schema | Sonda, inferência, dicas da C-API, camada curada, classificação de padrões, cache | Snapshot do schema da DLL 11 revisado; biblioteca com as 54 classes nas categorias certas |
| **M3** Fatia vertical (só leitura) | Janela principal, explorador, painel de propriedades genérico só leitura ("definido em arquivo:linha"), tela (geográfica ou auto-layout), solve snapshot em S, cores de tensão e dicas, console de consulta, mensagens | IEEE 13, 123 e 8500 abrem → seleção → inspeção → solve → colorido; o 8500 abre em ≤ 3 s e roda a ≥ 30 fps |
| **M4** Transações (sem interface) | Intenções, planejador, desfazer, SyncEngine só com reconstrução, verificador de consistência | Equivalência após edições aleatórias e desfazer total idêntico (byte e estado) |
| **M5** Edição pela interface | Painel editável (enum, referência, barra/nó, array/matriz, por enrolamento), editor de script com diagnósticos, console com diário | Interface, texto e console permanecem consistentes |
| **M6** Edição gráfica | Colocar, conectar com mapeamento de nós, mover, copiar, excluir em cascata, dividir, multisseleção, grade/encaixe/alinhamento, arquivo lateral, edição geográfica | Circuitos 4 e 13 barras montados pela interface ≡ scripts de referência |
| **M7** Estudos e resultados | Todos os modos, cancelamento, Monitors/Meters, sobreposições (carregamento, fluxos, perdas, sequência/desequilíbrio), perfil, curto, harmônicos | Projeto exportado rodado no `OpenDSScmd.exe` oficial bate com S (≤ 1e-9 pu) |
| **M8** Caminho incremental | `qualify_fastpath.py`, FastPathTable | Equivalência mantida; mediana de edição no 8500 ≤ 50 ms |
| **M9** Escala e distribuição | Orçamentos de 100 mil, cache de ladrilhos, exportação achatada e normalizada, PyInstaller, fluxo de troca de versão da DLL | Suíte de desempenho passa; máquina limpa roda sem OpenDSS instalado |

Depois da aprovação, a implementação começa pelo M0 e segue em ordem; cada marco depende do anterior.

## Verificação (testes automatizados)

- **Corpus:** em `OpenDSS-master\Distrib\IEEETestCases\` os casos 4, 13, 34, 37, 123, 8500 e LVTestCase; em `EPRITestCircuits\` os ckt5, ckt7 e ckt24; `Examples\GICExample` (LatLongCoords). Mais scripts sintéticos de estresse: comentários, aspas, `~`, abreviações, BatchEdit, Like, `@var`/RPN, caminhos com acento, BOM.
- **Famílias de teste:**
  1. Identidade byte a byte.
  2. Equivalência de execução (nativo × replay).
  3. Paridade com o parser nativo, incluindo fuzz com Hypothesis.
  4. Equivalência de edição: transações aleatórias, M ≡ VERIFY.
  5. Desfazer total.
  6. Execução externa no `C:\Program Files\OpenDSS\x64\OpenDSScmd.exe` comparando tensões e potências.
  7. Circuitos montados pela interface (pytest-qt).
  8. Snapshot do schema por hash da DLL.
  9. Desempenho (`-m perf`).

  Todos os testes de motor usam `pytest-timeout`.
- **Comandos:**
  - `python -m pytest tests -m "not perf"`
  - `python -m pytest tests/compat`
  - `python -m pytest -m perf`
  - `python -m dssdraw` (abrir `IEEE13Nodeckt.dss` e o `8500-Node\Master.dss`, resolver e conferir as cores e as dicas).
- **Dependências novas** (desenvolvimento): `hypothesis`; confirmar `pyproj`, que vem com o geopandas.

## Riscos e mitigações

| Risco | Mitigação |
|---|---|
| Comportamento da DLL com forms off em Show/Export | Sondado no M0 |
| Estado global e registro vazando entre execuções | Processo novo por reconstrução; registro isolado |
| Scripts exóticos | Instrução opaca e modo só-script, sem perda |
| Padrões dependentes de contexto | Classificação multi-contexto; a interface não afirma o que não é estático |
| Atualização da DLL do OpenDSS | Schema e FastPathTable por hash; testes de snapshot acusam as diferenças |
| Só Windows | Aceito; backend abstrato deixa espaço para outro motor como "compatível, não referência" |

## Arquivos de referência (somente leitura)

- `OpenDSS-master\Source\Executive\ExecHelper.pas`: `DoRedirect` (≈347), `AddObject` (≈1465), `DoBusCoordsCmd` (≈2534)
- `OpenDSS-master\Source\Executive\ExecCommands.pas`: `ProcessCommand` (488-707)
- `OpenDSS-master\Source\Parser\ParserDel.pas`: aspas, comentários, nomes de barra, matrizes
- `OpenDSS-master\Source\PDElements\Line.pas`, `Transformer.pas`, `PCElements\Load.pas`: efeitos colaterais
- `OpenDSS-master\Source\Common\DSSObject.pas`: PrpSequence/SaveWrite; `Common\DSSGlobals.pas`: globais e registro
- `OpenDSS-master\Source\Plot\DSSPlot.pas`: semântica do diagrama oficial
- `dss_capi-master\src\Common\DSSClass.pas`, `src\PDElements\Line.pas`: padrão para extrair as dicas de tipo
- `...\site-packages\py_dss_interface\` (`DSS.py`, `models\Parser`, `models\DSSProperties`, `models\DSSExecutive`)
