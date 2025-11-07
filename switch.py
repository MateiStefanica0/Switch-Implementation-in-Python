#!/usr/bin/python3
import sys
import struct
import wrapper
import threading
import time
from wrapper import recv_from_any_link, send_to_link, get_switch_mac, get_interface_name

MAC_Table = {} # CAM table is a dict
# mac -> [port, vlan_id]

TPID = 0x8200



def parse_ethernet_header(data):
    # Unpack the header fields from the byte array
    #dest_mac, src_mac, ethertype = struct.unpack('!6s6sH', data[:14])
    dest_mac = data[0:6]
    src_mac = data[6:12]

    # Extract ethertype. Under 802.1Q, this may be the bytes from the VLAN TAG
    ether_type = (data[12] << 8) + data[13]

    vlan_id = -1
    vlan_tci = -1
    # Check for VLAN tag (0x8200 in network byte order is b'\x82\x00')
    if ether_type == 0x8200:
        vlan_tci = int.from_bytes(data[14:16], byteorder='big')
        vlan_id = vlan_tci & 0x0FFF  # extract the 12-bit VLAN ID
        ether_type = (data[16] << 8) + data[17]

    return dest_mac, src_mac, ether_type, vlan_id, vlan_tci

def create_vlan_tag(ext_id, vlan_id):
    # Use EtherType = 8200h for our custom 802.1Q-like protocol.
    # PCP and DEI bits are used to extend the original VID.
    #
    # The ext_id should be the sum of all nibbles in the MAC address of the
    # host attached to the _access_ port. Ignore the overflow in the 4-bit
    # accumulator.
    #
    # NOTE: Include these 4 extensions bits only in the check for unicast
    #       frames. For multicasts, assume that you're dealing with 802.1Q.
    return struct.pack('!H', 0x8200) + \
           struct.pack('!H', ((ext_id & 0xF) << 12) | (vlan_id & 0x0FFF))

def function_on_different_thread():
    while True:
        time.sleep(1)

def is_unicast(mac):
    # instead of converting it to binary, i only have to check if the last bit of the 
    # first byte is 1, aka the second character of the first byte is one of {1, 3, 5, 7, 9, b, d, f}
    odd_bytes = ['1', '3', '5', '7', '9', 'b', 'd', 'f']
    if mac != "ff:ff:ff:ff:ff:ff" and not mac[1] in odd_bytes:
        return True
    return False

def is_trunk(interface_name):
    if interface_name[0:2] == "rr":
        return True
    else:
        return False

def calculate_vid_extension(mac):
    chars = mac.replace(':', "")
    sum = 0
    for char in chars:
        sum += int(char, 16) # base 16
    return sum & 0xf

def add_dot1q(old_data, vid, src_mac):
    new_data = bytearray()
    TCI = ((calculate_vid_extension(src_mac) & 0xF) << 12) | (vid & 0xFFF)

    return bytes(new_data + old_data[0:12] + TPID.to_bytes(2, 'big') + TCI.to_bytes(2, 'big') + old_data[12:])

def remove_dot1q(old_data, src_mac):
    new_data = old_data[0:12] + old_data[16:]
    control_extension = calculate_vid_extension(src_mac)
    frame_extension = (int.from_bytes(old_data[14:16], 'big') >> 12) & 0xF
    return control_extension == frame_extension, bytes(new_data)
    # also check wether the extension is right

def prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, check_extension):
    if not is_recv_interface_trunk and not is_send_interface_trunk:
        # accesss -> access
        print('a -> a , l-am lasat la fel')
        return frame, len(frame)
    elif not is_recv_interface_trunk and is_send_interface_trunk:
        # i have to add the .1q tag
        frame = add_dot1q(frame, vlan_id, src_mac)
        print('a -> t, am pus')
        return frame, len(frame)

    elif is_recv_interface_trunk and not is_send_interface_trunk:
        # i have to remove the .1q tag
        # i also have to check the control sum
        is_extension_right, new_frame = remove_dot1q(frame, dest_mac)
        print('t -> a, am scos')

        if check_extension and not is_extension_right:
            return None, 0
        
        return new_frame, len(new_frame)

    else:
        # recv from trunk, sent to trunk
        print('t -> t, am lasat la fel')
        return frame, len(frame)

def find_valid_interfaces(switch_id, vlan_id):
        interfaces = []
        file = f"./configs/switch{switch_id}.cfg"
        with open(file) as f:
            lines = []
            for line in f.readlines():
                line = line.strip()
                if line:
                    lines.append(line)
            # am toate liniile
            # trebuie sa iterez prin ele si sa le caut pe cele care au vlan-ul = vlan_id sau care sunt TRUNK
            for line in lines[1:]:
                words = line.split()
                if words[0].startswith('rr'):
                    # trunk
                    interfaces.append((words[0], 't'))
                else:
                    if int(words[1]) == vlan_id:
                        interfaces.append((words[0], 'a'))
        return interfaces

# TASK 1
def forward(dest_mac, src_mac, interface, length, frame, vlan_id, num_interfaces, switch_id):
    MAC_Table[src_mac] = [interface, vlan_id]

    # i have to check the type of interfaces 
    
    is_recv_interface_trunk = is_trunk(get_interface_name(interface))
    print('interfata era trunk?', is_recv_interface_trunk)
    # check if it is unicast
    if is_unicast(dest_mac):
        print('adresa unicast')
        if dest_mac in MAC_Table:
            # sending to known unicast
            print('stiu adresa unicast')
            port_dest, vlan_dest = MAC_Table[dest_mac]
            print('trimit pe vlan', vlan_dest)
            if vlan_dest != vlan_id:
                print("nu sunt in acelasi vlan")
                return
            is_send_interface_trunk = is_trunk(get_interface_name(MAC_Table[dest_mac][0]))
            print('interfata dest e trunk?', is_send_interface_trunk)

            # i have to check if src and dst are in the same vlan


            frame, length = prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, True)
            print('done preparing')
            if frame == None:
                # the frame didn't pass the extension test
                return

            send_to_link(MAC_Table[dest_mac][0], length, frame)
            print('sent')
        else:
            # Unknown unicast: try to look in the config file for allowed VLANs
            print('unknown unicast, looking in config')
            interfaces = find_valid_interfaces(switch_id, vlan_id)

            # trimitem frame-ul pe toate interfetele valide
            for o in range(num_interfaces):
                if o == interface:
                    continue  # nu trimitem pe portul de recepție

                # caut sa vad daca interfata asta e valida
                ok = False
                for i in range(len(interfaces)):
                    if get_interface_name(o) == interfaces[i][0]:
                        ok = True
                        if interfaces[i][1] == 't':
                            is_send_interface_trunk = True
                        else:
                            is_send_interface_trunk = False
                if ok:
                    # interfata e valida
                    new_frame, new_length = prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, False)
                    if new_frame is not None:
                        send_to_link(o, new_length, new_frame)


    else:  # broadcast / multicast / necunoscut
        print('nu e unicast, broadcast/multicast')
        print('vlan id', vlan_id)

        interfaces = find_valid_interfaces(switch_id, vlan_id)

        # trimitem frame-ul pe toate interfetele valide
        for o in range(num_interfaces):
            if o == interface:
                continue  # nu trimitem pe portul de recepție

            # caut sa vad daca interfata asta e valida
            ok = False
            for i in range(len(interfaces)):
                if get_interface_name(o) == interfaces[i][0]:
                    ok = True
                    if interfaces[i][1] == 't':
                        is_send_interface_trunk = True
                    else:
                        is_send_interface_trunk = False
            if ok:
                # interfata e valida
                new_frame, new_length = prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, False)
                if new_frame is not None:
                    send_to_link(o, new_length, new_frame)
                    print(f'Sent broadcast to port {o}')





def main():
    # init returns the max interface number. Our interfaces
    # are 0, 1, 2, ..., init_ret value + 1
    switch_id = sys.argv[1]

    num_interfaces = wrapper.init(sys.argv[2:])
    
    interfaces = range(0, num_interfaces)

    print("# Starting switch with id {}".format(switch_id), flush=True)
    print("[INFO] Switch MAC", ':'.join(f'{b:02x}' for b in get_switch_mac()))


    # Example of running a function on a separate thread.
    t = threading.Thread(target=function_on_different_thread)
    t.start()

    # Printing interface names
    for i in interfaces:
        print(get_interface_name(i))

    while True:
        # Note that data is of type bytes([...]).
        # b1 = bytes([72, 101, 108, 108, 111])  # "Hello"
        # b2 = bytes([32, 87, 111, 114, 108, 100])  # " World"
        # b3 = b1[0:2] + b[3:4].
        interface, data, length = recv_from_any_link()

        dest_mac, src_mac, ethertype, vlan_id, vlan_tci = parse_ethernet_header(data)

        # Print the MAC src and MAC dst in human readable format
        dest_mac = ':'.join(f'{b:02x}' for b in dest_mac)
        src_mac = ':'.join(f'{b:02x}' for b in src_mac)

        # Note. Adding a VLAN tag can be as easy as
        # tagged_frame = data[0:12] + create_vlan_tag(5, 10) + data[12:]

        print(f'Destination MAC: {dest_mac}')
        print(f'Source MAC: {src_mac}')
        print(f'EtherType: {ethertype}')

        print("Received frame of size {} on interface {}".format(length, interface), flush=True)

        # TODO: Implement forwarding with learning

        # first, add the vlan

        if vlan_id == -1:
            file = "./configs/switch" + str(switch_id) + ".cfg"
            with open(file) as f:
                lines = []
                for line in f.readlines():
                    line = line.strip()
                    if line:
                        lines.append(line)
                name = get_interface_name(interface)
                for line in lines[1:]: # ignore the forst line
                    words = line.split(' ')
                    if name == words[0]:
                        vlan_id = int(words[1])



        print('am primit din vlan', vlan_id)
        forward(dest_mac, src_mac, interface, length, data, vlan_id, num_interfaces, switch_id)
        # TODO: Implement VLAN support
        # TODO: Implement STP support

        # data is of type bytes.
        # send_to_link(i, length, data)

if __name__ == "__main__":
    main()
