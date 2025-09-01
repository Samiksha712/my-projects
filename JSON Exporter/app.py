import json
import re
from flask import Flask, request, jsonify
from flask_cors import CORS
import mysql.connector


app = Flask(__name__)
CORS(app)


DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '@Samiksha12',
    'database': 'geojson_data'
}


def sanitize_identifier(name):
    """Sanitizes a string to be a safe SQL table or column name."""
    name = re.sub(r'[^0-9a-zA-Z_]', '_', name)
    if name and name[0].isdigit():
        name = '_' + name
    return name


def generate_sql_string(geojson_data, table_name, db_type):

    if not geojson_data or geojson_data.get('type') != 'FeatureCollection' or not geojson_data.get('features'):
        raise ValueError("Invalid or empty GeoJSON FeatureCollection.")


    features = geojson_data['features']
    
  
    headers = list(features[0].get('properties', {}).keys())
    safe_headers = [sanitize_identifier(h) for h in headers]
    safe_table_name = sanitize_identifier(table_name)
    
    sql_commands = []

    if db_type == 'postgresql':
        sql_commands.append('CREATE EXTENSION IF NOT EXISTS postgis;')


    column_definitions = [f"id INT AUTO_INCREMENT PRIMARY KEY" if db_type == 'mysql' else "id SERIAL PRIMARY KEY"]
    for header in safe_headers:
        col_name_quoted = f"`{header}`" if db_type == 'mysql' else f'"{header}"'
        column_definitions.append(f"{col_name_quoted} TEXT")


    if db_type == 'mysql':
        column_definitions.append("`geometry` JSON")
        table_name_quoted = f"`{safe_table_name}`"
    else: 
        column_definitions.append('"geometry" GEOMETRY(Geometry, 4326)')
        table_name_quoted = f'"{safe_table_name}"'


    create_table_sql = f"CREATE TABLE IF NOT EXISTS {table_name_quoted} ({', '.join(column_definitions)});"
    sql_commands.append(create_table_sql)


    insert_headers = [f"`{h}`" for h in safe_headers] if db_type == 'mysql' else [f'"{h}"' for h in safe_headers]
    
    for feature in features:
        properties = feature.get('properties', {})
        values = []
        for header in headers: 
            value = properties.get(header)
            if value is None:
                values.append("NULL")
            else:
                escaped_value = str(value).replace("'", "''")
                values.append(f"'{escaped_value}'")
        
        geometry_str = json.dumps(feature.get('geometry'))
        geometry_str_escaped = geometry_str.replace("'", "''")


        if db_type == 'mysql':
            values.append(f"'{geometry_str_escaped}'")
            geom_col_name = '`geometry`'
        else: 
            values.append(f"ST_SetSRID(ST_GeomFromGeoJSON('{geometry_str_escaped}'), 4326)")
            geom_col_name = '"geometry"'


        insert_sql = f"INSERT INTO {table_name_quoted} ({', '.join(insert_headers)}, {geom_col_name}) VALUES ({', '.join(values)});"
        sql_commands.append(insert_sql)


    return '\n'.join(sql_commands)


@app.route('/generate-sql', methods=['POST'])
def generate_sql_endpoint():
    """Endpoint to generate and return a SQL file content as a string."""
    try:
        payload = request.get_json()
        if not payload:
            return jsonify({'message': 'No JSON payload received'}), 400


        table_name = payload.get('tableName')
        geojson_data = payload.get('data')
        db_type = payload.get('dbType')


        if not all([table_name, geojson_data, db_type]):
            return jsonify({'message': 'Missing tableName, data, or dbType'}), 400
        
        if db_type not in ['mysql', 'postgresql']:
            return jsonify({'message': "Invalid dbType. Must be 'mysql' or 'postgresql'."}), 400


        sql_content = generate_sql_string(geojson_data, table_name, db_type)
        
        return jsonify({
            'message': 'SQL content generated successfully.',
            'sql': sql_content
        }), 200


    except ValueError as ve:
        return jsonify({'message': f"Data error: {ve}"}), 400
    except Exception as e:
        return jsonify({'message': f"An unexpected server error occurred: {e}"}), 500


@app.route('/upload-geojson', methods=['POST'])
def upload_geojson():
    db_connection = None
    try:
        payload = request.get_json()
        if not payload:
            return jsonify({'message': 'No JSON payload received'}), 400
        table_name_raw = payload.get('tableName')
        edited_headers = payload.get('headers')
        geojson_data = payload.get('data')
        if not all([table_name_raw, edited_headers, geojson_data]):
            return jsonify({'message': 'Missing required fields: tableName, headers, or data'}), 400


        safe_table_name = sanitize_identifier(table_name_raw)
        safe_column_names = [sanitize_identifier(h) for h in edited_headers]


        if not safe_table_name or not all(safe_column_names):
            return jsonify({'message': 'Invalid table or column names after sanitization.'}), 400
        
        db_connection = mysql.connector.connect(**DB_CONFIG)
        cursor = db_connection.cursor()


        column_definitions = [f"`id` INT AUTO_INCREMENT PRIMARY KEY"]
        for col_name in safe_column_names:
            column_definitions.append(f"`{col_name}` TEXT")
        column_definitions.append("`geometry` JSON")


        create_table_sql = f"CREATE TABLE IF NOT EXISTS `{safe_table_name}` ({', '.join(column_definitions)})"
        cursor.execute(create_table_sql)


        insert_cols_sql = ', '.join([f'`{col}`' for col in safe_column_names] + ['`geometry`'])
        placeholders = ', '.join(['%s'] * (len(safe_column_names) + 1))
        insert_sql = f"INSERT INTO `{safe_table_name}` ({insert_cols_sql}) VALUES ({placeholders})"
        
        rows_to_insert = []
        for feature in geojson_data.get('features', []):
            properties = feature.get('properties', {})
            row_values = [properties.get(header) for header in edited_headers]
            geometry_str = json.dumps(feature.get('geometry'))
            row_values.append(geometry_str)
            rows_to_insert.append(tuple(row_values))


        if rows_to_insert:
            cursor.executemany(insert_sql, rows_to_insert)


        db_connection.commit()
        
        return jsonify({
            'message': f"Successfully imported {len(rows_to_insert)} features into table '{safe_table_name}'."
        }), 200


    except mysql.connector.Error as err:
        return jsonify({'message': f"Database error: {err}"}), 500
    except Exception as e:
        return jsonify({'message': f"An unexpected server error occurred: {e}"}), 500
    finally:
        if db_connection and db_connection.is_connected():
            cursor.close()
            db_connection.close()


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)
