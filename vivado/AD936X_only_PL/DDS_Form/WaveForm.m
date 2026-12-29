width=12;   %ROM data width
depth=2^12; %ROM depth
y=0:(depth-1); 
data = fix(2^10*sin(2*pi*y/depth)/2+2^11)
data=fliplr(data); %Reverse the array: order becomes N-1, ..., 2, 1, 0
fid = fopen('9361.coe', 'w'); % Open a .coe file

% First line of a ROM .coe file must be this string; the number is the radix (10 here, 16 for hex)
fprintf(fid,'memory_initialization_radix=10;\n'); 

% Second line of a ROM .coe file must be this string
fprintf(fid,'memory_initialization_vector=\n'); 

% Write all values but the last, comma-separated, one per line
fprintf(fid,'%d,\n',data(1:end-1));
 
% Write the last value, ending with a semicolon
fprintf(fid,'%d;\n',data(end)); 
fclose(fid);  % Close the file
