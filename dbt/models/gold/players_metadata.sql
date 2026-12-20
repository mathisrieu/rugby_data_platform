{% set GOLD_PATH = var('GOLD_PATH', 'all') %}
{% set SILVER_PATH = var('SILVER_PATH', 'all') %}

{% set silver_glob = SILVER_PATH ~ '/players_metadata/*.json' %}
{% set teams_rosters_file = SILVER_PATH ~ '/teams/teams_rosters.json' %}

{% set gold_file = GOLD_PATH ~ '/players_metadata/players_metadata.parquet' %}

{{ config(
    materialized='external',
    location=gold_file,
    format='parquet'
) }}

-- Gold : référentiel des joueurs (un joueur par ligne), à partir des JSON Silver (un fichier par joueur).
-- Le schéma est déclaré explicitement pour rester stable, même si une colonne est vide sur tout le lot.
-- L'équipe actuelle et l'URL RugbyPass viennent des effectifs RugbyPass (silver/teams/teams_rosters.json),
-- joints sur rugbypass_player_id : ils sont plus à jour que la correspondance figée dans les feuilles de match Silver.

WITH roster_players AS (
    SELECT
        team,
        UNNEST(players).player_name AS rugbypass_player_id,
        UNNEST(players).player_url AS rugbypass_player_url
    FROM read_json(
        '{{ teams_rosters_file }}',
        format = 'auto',
        columns = {
            team: 'VARCHAR',
            players: 'STRUCT(player_name VARCHAR, player_url VARCHAR)[]'
        }
    )
),

player_teams AS (
    -- un slug RugbyPass présent dans plusieurs effectifs (homonymes, ex : sean-o'brien) est ambigu :
    -- l'équipe reste vide plutôt que d'en choisir une au hasard
    SELECT
        rugbypass_player_id,
        CASE WHEN COUNT(DISTINCT team) = 1 THEN ANY_VALUE(team) END AS team,
        -- même slug dans deux effectifs avec la même URL = même joueur (transfert) : l'URL reste sûre
        CASE WHEN COUNT(DISTINCT rugbypass_player_url) = 1 THEN ANY_VALUE(rugbypass_player_url) END AS rugbypass_player_url
    FROM roster_players
    GROUP BY rugbypass_player_id
),

players AS (
SELECT
    allrugby_player_id,
    allrugby_player_url,
    rugbypass_player_id,
    rugbypass_player_url,
    last_name,
    first_name,
    display_name,
    full_name,
    age,
    height_cm,
    weight_kg,
    photo_url,
    nationality,
    country_flag,
    main_position,
    other_positions,
    CAST(scraped_at AS TIMESTAMPTZ) AS scraped_at
FROM read_json(
    '{{ silver_glob }}',
    format = 'auto',
    columns = {
        allrugby_player_id: 'VARCHAR',
        allrugby_player_url: 'VARCHAR',
        rugbypass_player_id: 'VARCHAR',
        rugbypass_player_url: 'VARCHAR',
        last_name: 'VARCHAR',
        first_name: 'VARCHAR',
        display_name: 'VARCHAR',
        full_name: 'VARCHAR',
        age: 'INTEGER',
        height_cm: 'INTEGER',
        weight_kg: 'INTEGER',
        photo_url: 'VARCHAR',
        nationality: 'VARCHAR',
        country_flag: 'VARCHAR',
        main_position: 'VARCHAR',
        other_positions: 'VARCHAR[]',
        scraped_at: 'VARCHAR'
    }
)
-- sécurité : un seul enregistrement par joueur (le plus récent) si un doublon apparaissait
QUALIFY ROW_NUMBER() OVER (PARTITION BY allrugby_player_id ORDER BY scraped_at DESC) = 1
)

SELECT
    players.allrugby_player_id,
    players.allrugby_player_url,
    players.rugbypass_player_id,
    -- URL des effectifs ; à défaut (joueur absent des effectifs), celle reprise des feuilles de match
    COALESCE(player_teams.rugbypass_player_url, players.rugbypass_player_url) AS rugbypass_player_url,
    player_teams.team,
    players.* EXCLUDE (allrugby_player_id, allrugby_player_url, rugbypass_player_id, rugbypass_player_url)
FROM players
LEFT JOIN player_teams
    ON players.rugbypass_player_id = player_teams.rugbypass_player_id
